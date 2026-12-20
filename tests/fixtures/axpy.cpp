// Build the same translation unit with g++, hipcc or nvcc.
#if defined(__CUDACC__) || defined(__HIP__) || defined(__HIPCC__)
#define AXPY_GPU
#include <hiphpclib/runtime.hpp>
#endif

#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

#ifdef AXPY_GPU
namespace gpu = hiphpclib::runtime;

__global__ void axpy_kernel(float alpha, const float* x, float* y, int count) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < count) {
        y[i] = alpha * x[i] + y[i];
    }
}

void axpy(float alpha, const std::vector<float>& x, std::vector<float>& y, int device) {
    gpu::check(gpu::set_device(device), "select GPU");
    gpu::DeviceBuffer<float> device_x;
    gpu::DeviceBuffer<float> device_y;
    device_x.upload(x);
    device_y.upload(y);

    const int count = static_cast<int>(x.size());
    constexpr int block = 128;
    const int grid = (count + block - 1) / block;
    axpy_kernel<<<grid, block>>>(alpha, device_x.data(), device_y.data(), count);
    gpu::check(gpu::last_error(), "launch AXPY");
    device_y.download(y);
}

void list() {
    for (const auto& device : gpu::list_devices()) {
        std::cout << device.index << ' ' << device.name << " PCI " << device.pci_address << '\n';
    }
}
#else
void axpy(float alpha, const std::vector<float>& x, std::vector<float>& y, int device) {
    if (device != 0) {
        throw std::invalid_argument("CPU device index must be zero");
    }
    for (std::size_t i = 0; i < x.size(); ++i) {
        y[i] = alpha * x[i] + y[i];
    }
}

void list() {
    std::cout << "0 CPU\n";
}
#endif

void verify(int device) {
    // All terms are small binary fractions. Compare exactly, including the tail
    // of an incomplete GPU block.
    constexpr int count = 131071;
    constexpr float alpha = 1.75f;
    std::vector<float> x(count);
    std::vector<float> y(count);
    for (int i = 0; i < count; ++i) {
        x[i] = (i % 257 - 128) / 8.0f;
        y[i] = (i % 113 - 56) / 4.0f;
    }
    const auto original = y;
    axpy(alpha, x, y, device);
    for (int i = 0; i < count; ++i) {
        const double expected = static_cast<double>(alpha) * x[i] + original[i];
        if (y[i] != expected) {
            throw std::runtime_error("Incorrect result at index " + std::to_string(i));
        }
    }
    std::cout << "Verified " << count << " AXPY elements\n";
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "--list") {
            list();
        } else {
            verify(argc == 1 ? 0 : std::stoi(argv[1]));
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
