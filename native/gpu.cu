#include <hiphpclib/runtime.hpp>

#include "protocol.hpp"

namespace gfxhpc {

namespace runtime = hiphpclib::runtime;

class DeviceGeometry {
public:
    void upload(const render_detail::Geometry& source, render_detail::SceneView& view) {
        nodes_.upload(source.nodes);
        objects_.upload(source.objects);
        view.nodes = nodes_.data();
        view.objects = objects_.data();
        view.node_count = static_cast<int>(source.nodes.size());
    }

private:
    runtime::DeviceBuffer<render_detail::Node> nodes_;
    runtime::DeviceBuffer<render_detail::Primitive> objects_;
};


__global__ void render_kernel(Settings settings, const int* rows, int count, Pixel* output) {
    const int index = blockIdx.x * blockDim.x + threadIdx.x;
    if (index < count) {
        const int row = index / settings.width;
        const int x = index - row * settings.width;
        output[index] = render_pixel(settings, x, rows[row]);
    }
}

class GpuBackend {
public:
    explicit GpuBackend(int index) : index_(index) {
        runtime::check(runtime::set_device(index), "set device");
        runtime::check(runtime::properties(&properties_, index), "get properties");
    }

    std::string description() const {
        char pci[64]{};
        runtime::check(runtime::pci_id(pci, sizeof(pci), index_), "get PCI address");
        return std::string(runtime::platform) + " " + properties_.name + " PCI " + pci;
    }

    static void list() {
        int count = 0;
        runtime::check(runtime::device_count(&count), "get count");
        for (int index = 0; index < count; ++index) {
            const GpuBackend device(index);
            std::cout << index << ' ' << device.description() << '\n';
        }
    }

    render_detail::SceneView load_mesh(std::istream& input, int count) {
        const auto geometry = render_detail::read_mesh(input, count);
        render_detail::SceneView view{};
        mesh_.upload(geometry, view);
        runtime::check(runtime::synchronize(), "mesh upload");
        return view;
    }

    void prepare(const Job& job) {
        require(job.tuning > 0 && job.tuning <= properties_.maxThreadsPerBlock,
                "Invalid GPU block size");
        rows_.upload(job.rows);
        pixels_.reserve(job.pixels.size());
        settings_ = job.settings;
        if (job.geometry) {
            transient_.upload(*job.geometry, settings_.custom);
        }
        runtime::check(runtime::synchronize(), "prepare");
    }

    void render(Job& job) {
        const int count = static_cast<int>(job.pixels.size());
        const int block = job.tuning;
        const int grid = (count + block - 1) / block;
        render_kernel<<<grid, block>>>(settings_, rows_.data(), count, pixels_.data());
        runtime::check(runtime::last_error(), "kernel launch");
        runtime::check(runtime::copy(job.pixels.data(), pixels_.data(),
                                     job.pixels.size() * sizeof(Pixel), runtime::to_host),
                       "read back image");
        runtime::check(runtime::synchronize(), "finish render");
    }

private:
    int index_;
    runtime::Properties properties_{};
    Settings settings_{};
    DeviceGeometry mesh_;
    DeviceGeometry transient_;
    runtime::DeviceBuffer<int> rows_;
    runtime::DeviceBuffer<Pixel> pixels_;
};

}  // namespace gfxhpc

int main(int argc, char** argv) {
    return gfxhpc::serve<gfxhpc::GpuBackend>(argc, argv);
}
