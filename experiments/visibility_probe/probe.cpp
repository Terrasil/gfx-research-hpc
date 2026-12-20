#include "visibility.hpp"

struct Policy {
    std::string name;
    Proxy foreign[2];
    Count bytes[2]{}, queries[2]{}, tests{}, false_skips{};
};

struct Trial {
    SceneView scene;
    Pair roots;
    std::vector<Policy> modes;
    Count hits{}, rays{}, local{}, remote{};

    explicit Trial(SceneView s) : scene(s) {
        require(scene.light_count > 0 && !scene.ground, "Expected a lit mesh");
        require(scene.node_count >= 3 && scene.nodes[0].count == 0, "Too few primitives");
        roots = {1, scene.nodes[1].escape};
        modes.emplace_back().name = "local_first";
        for (int depth : {0, 2, 4, 6, 8, 10}) {
            Policy& p = modes.emplace_back();
            p.name = "bvh" + std::to_string(depth);
            for (int side : {0, 1}) {
                p.foreign[side].copy(scene.nodes, roots[1-side], depth);
                p.bytes[side] = p.foreign[side].boxes.size() * sizeof(Box);
            }
        }
        Policy& full = modes.emplace_back();
        full.name = "replica";
        for (int side : {0, 1}) {
            const int root = roots[1-side];
            const int end = scene.nodes[root].escape;
            full.bytes[side] = (end - root) * sizeof(Node);
            for (int i = root; i < end; ++i)
                full.bytes[side] += scene.nodes[i].count * sizeof(Primitive);
        }
    }

    void shadow(int owner, const Ray& ray, float limit) {
        ++rays;
        const bool ref = trace_custom<true>(ray, scene, limit).distance < limit;
        if (subtree<true>(scene, roots[owner], ray, limit).distance < limit) {
            ++local;
            require(ref, "Local blocker absent from full traversal");
            return;
        }
        const bool blocked = subtree<true>(scene, roots[1-owner], ray, limit).distance < limit;
        require(blocked == ref, "Partitioned visibility differs from full traversal");
        remote += blocked;
        ++modes.front().queries[owner];
        bool previous = true;
        for (std::size_t i = 1; i + 1 < modes.size(); ++i) {
            Policy& p = modes[i];
            const bool send = p.foreign[owner].possible(ray, limit, p.tests);
            require(!send || previous, "Deeper proxy increased query set");
            p.false_skips += !send && blocked;
            p.queries[owner] += send;
            previous = send;
        }
    }


};

int main() try {
    int width{}, height{}, spp{};
    unsigned seed{};
    std::string path, counts, payload;
    std::getline(std::cin, path);
    std::getline(std::cin, counts);
    std::istringstream sizes(counts);
    sizes >> width >> height >> spp >> seed;
    require(width > 0 && height > 0 && spp > 0, "Invalid sampling parameters");
    const int count = read_mesh_count(sizes);
    std::getline(std::cin, payload);
    std::istringstream view(payload);
    std::ifstream input(path, std::ios::binary);
    require(input.good(), "Cannot open triangle buffer");
    auto geometry = read_mesh(input, count);
    SceneView bound{};
    geometry.bind(bound);
    Trial trial(read_mesh_view(view, width, height, bound));
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            const auto camera = pixel_camera(trial.scene.camera, x, y);
            for (int n = 0; n < spp; ++n) {
                Sampler rng = sample_path(pixel_key(seed, x, y), n);
                primary(trial.scene, trial.roots, trial.hits, camera.primary_ray(rng),
                        [&](int owner, const Ray& ray, float limit) { trial.shadow(owner, ray, limit); });
            }
        }
    }
    require(trial.rays > 0, "No shadow rays generated");
    std::cout << "policy,primary_hits,shadow_rays,local_blocked,remote_blocked,queries,"
                 "left_to_right,right_to_left,box_tests,bytes_left,bytes_right,false_skips\n";
    for (const auto& p : trial.modes) {
        std::cout << p.name << ',' << trial.hits << ',' << trial.rays << ','
                  << trial.local << ',' << trial.remote << ',' << p.queries[0] + p.queries[1]
                  << ',' << p.queries[0] << ',' << p.queries[1] << ',' << p.tests
                  << ',' << p.bytes[0] << ',' << p.bytes[1] << ',' << p.false_skips << '\n';
        require(!p.false_skips, "False skip of a remote blocker");
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
