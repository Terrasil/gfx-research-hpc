#include "visibility.hpp"
#include <mpi.h>
#include <random>
#include <climits>

// Both workers keep the entire scene to verify each decision. Timed partitioned
// runs can only test triangles within the owner's subtree.
struct Query { Ray ray; float limit; };
static_assert(sizeof(Query) == 28 && std::is_trivially_copyable_v<Query>);
using Byte = unsigned char;
constexpr int width = 96, height = 54, spp = 4;
constexpr std::array<int, 3> depths{0,6,10};
constexpr int capacity = 4096;
constexpr int repetitions = 5;
constexpr unsigned price = 64;
constexpr int stride = 32;
struct Stage {
    SceneView scene;
    int rank, peer;
    Pair roots;
    std::array<Proxy,3> proxy;
    std::vector<Query> rays, pending, send;
    std::vector<int> index, pending_index;
    std::vector<Byte> truth, output;
    std::array<Query,capacity> incoming;
    std::array<Byte,capacity> reply, received;

    Stage(SceneView s, int r):scene(s),rank(r),peer(1-r),roots{1,s.nodes[1].escape} {
        require(scene.light_count > 0 && !scene.ground && s.node_count >= 3 &&
                !s.nodes[0].count, "Requires a BVH with two children and lights");
        for (int i=0;i<3;++i) proxy[i].copy(s.nodes,roots[peer],depths[i]);
    }

    void setup(unsigned seed) {
        rays.clear();
        truth.clear();
        Count hits=0;
        for (int y=0;y<height;++y) for (int x=0;x<width;++x) {
            const auto cam=pixel_camera(scene.camera,x,y);
            for (int n=0;n<spp;++n) {
                Sampler rng=sample_path(pixel_key(seed,x,y),n);
                primary(scene,roots,hits,cam.primary_ray(rng),[&](int owner,const Ray& ray,float t){
                    if (rank == owner) {
                        rays.push_back({ray,t});
                        truth.push_back(trace_custom<true>(ray,scene,t).distance < t);
                    }
                });
            }
        }
        output.resize(rays.size());
        for (auto v : {&pending,&send}) v->reserve(rays.size());
        for (auto v : {&index,&pending_index}) v->reserve(rays.size());
    }

    bool local(const Query& q) const {
        return subtree<true>(scene,roots[rank],q.ray,q.limit).distance < q.limit;
    }

    int choose() const {
        Count best=UINT64_MAX;
        int choice=0;
        for (int i=0;i<3;++i) {
            Count tests=0,queries=0;
            for (std::size_t k=0;k<pending.size();k+=stride) {
                auto& q=pending[k];
                queries+=proxy[i].possible(q.ray,q.limit,tests);
            }
            const auto score=tests+price*queries;
            if (score<best) { best=score; choice=i; }
        }
        return choice;
    }

    // One count exchange per rank, then the same number of synchronized exchanges
    // on both ranks. A shorter queue sends empty requests for the remaining rounds.
    int exchange(int batch) {
        int n=int(send.size()), other=0;
        MPI_Sendrecv(&n,1,MPI_INT,peer,1,&other,1,MPI_INT,peer,1,MPI_COMM_WORLD,MPI_STATUS_IGNORE);
        const int rounds=(std::max(n,other)+batch-1)/batch;
        for (int page=0;page<rounds;++page) {
            int offset=page*batch;
            int a=std::clamp(n-offset,0,batch),b=std::clamp(other-offset,0,batch);
            MPI_Sendrecv(a? &send[offset] : nullptr,a*int(sizeof(Query)),MPI_BYTE,peer,2,
                         incoming.data(),b*int(sizeof(Query)),MPI_BYTE,peer,2,MPI_COMM_WORLD,MPI_STATUS_IGNORE);
            for (int i=0;i<b;++i) reply[i]=local(incoming[i]);
            MPI_Sendrecv(reply.data(),b,MPI_BYTE,peer,3,received.data(),a,MPI_BYTE,peer,3,
                         MPI_COMM_WORLD,MPI_STATUS_IGNORE);
            for (int i=0;i<a;++i) output[index[offset+i]]=received[i];
        }
        return rounds;
    }

    void bench(const std::string& name,unsigned seed,int iteration,int pos,int mode,int batch) {
        const char* names[]={"bvh0","bvh6","bvh10","select","replica"};
        int selected=-1,rounds=0;
        Count tests=0;
        MPI_Barrier(MPI_COMM_WORLD);
        double start=MPI_Wtime();
        send.clear();
        index.clear();
        pending.clear();
        pending_index.clear();
        if (mode==4) {
            for (std::size_t i=0;i<rays.size();++i) {
                const auto& q=rays[i];
                output[i]=trace_custom<true>(q.ray,scene,q.limit).distance < q.limit;
            }
        } else {
            for (std::size_t i=0;i<rays.size();++i) {
                output[i]=local(rays[i]);
                if (!output[i]) {
                    pending.push_back(rays[i]);
                    pending_index.push_back(int(i));
                }
            }
            int pick=mode==3 ? choose() : mode;
            selected=depths[pick];
            for (std::size_t i=0;i<pending.size();++i) {
                auto& q=pending[i];
                if (proxy[pick].possible(q.ray,q.limit,tests)) {
                    send.push_back(q);
                    index.push_back(pending_index[i]);
                }
            }
            rounds=exchange(batch);
        }
        double ms=1000*(MPI_Wtime()-start), critical=0;
        require(output==truth,"Mismatch against the full BVH");
        MPI_Reduce(&ms,&critical,1,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD);
        int fields[3]={int(rays.size()),int(send.size()),selected}, all[6]{};
        MPI_Gather(fields,3,MPI_INT,all,3,MPI_INT,0,MPI_COMM_WORLD);
        if (!rank && iteration>0) {
            int requests=all[1]+all[4];
            std::cout<<name<<','<<seed<<','<<batch<<','<<iteration<<','<<pos<<','<<names[mode]
                     <<','<<all[0]+all[3]<<','<<all[1]<<','<<all[4]<<','<<all[2]<<','<<all[5]
                     <<','<<rounds<<','<<(mode==4 ? 0 : 2+4*rounds)<<','
                     <<(mode==4 ? 0 : 2*sizeof(int)+requests*(sizeof(Query)+1))<<','<<critical<<'\n';
        }
    }
};

int main(int argc,char** argv) {
    MPI_Init(&argc,&argv);
    int ranks=0,rank=0;
    MPI_Comm_size(MPI_COMM_WORLD,&ranks);
    MPI_Comm_rank(MPI_COMM_WORLD,&rank);
    try {
        require(ranks==2 && argc==2,"Run with two MPI ranks and a shared input file");
        std::ifstream input(argv[1]);
        require(input.good(),"Missing input file");
        std::string name,path,counts,payload;
        if (!rank) std::cout<<"view,seed,batch,repeat,position,method,shadow_rays,left_queries,right_queries,"
                              "depth_left,depth_right,rounds,messages,payload_bytes,ms\n";
        while (std::getline(input,name)) {
            std::getline(input,path);
            std::getline(input,counts);
            std::getline(input,payload);
            std::ifstream mesh(path,std::ios::binary);
            require(mesh.good(),"Missing mesh");
            std::istringstream sizes(counts),view(payload);
            auto geometry=read_mesh(mesh,read_mesh_count(sizes));
            SceneView bound{};
            geometry.bind(bound);
            auto current=read_mesh_view(view,width,height,bound);
            require(current.node_count>=3,"BVH too small");
            Stage stage(current,rank);
            if (!rank) std::cerr<<name<<std::endl;
            for (unsigned seed : {8293u,12973u,64499u}) {
                stage.setup(seed);
                for (int it=0;it<=repetitions;++it) {
                    std::array<int,10> ids{0,1,2,3,4,5,6,7,8,9};
                    if (!rank) {
                        std::mt19937 rng(seed+it*5671u);
                        std::shuffle(ids.begin(),ids.end(),rng);
                    }
                    MPI_Bcast(ids.data(),10,MPI_INT,0,MPI_COMM_WORLD);
                    int pos=0;
                    for (int id:ids) stage.bench(name,seed,it,++pos,id%5,id<5 ? 64 : capacity);
                }
            }
            if (!rank) std::cout.flush();
        }
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<std::endl;
        MPI_Abort(MPI_COMM_WORLD,1);
        return 1;
    }
    MPI_Finalize();
}
