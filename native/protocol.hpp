#pragma once

#include "render/render.hpp"
#include "render/scene_input.hpp"

#include <chrono>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace gfxhpc {

static_assert(sizeof(Pixel) == 12 && std::numeric_limits<float>::is_iec559);

inline void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

struct Job {
    // Own the scene backing the pointers in Settings across moves of this job.
    std::unique_ptr<render_detail::Geometry> geometry;
    Settings settings{};
    int tuning = 0;
    std::vector<int> rows;
    std::vector<Pixel> pixels;
};

inline Job read_job(std::istream& input, const render_detail::SceneView& mesh,
                    int sample_offset = 0) {
    Job job;
    auto& s = job.settings;
    int count = 0;
    input >> s.width >> s.height >> s.samples >> s.depth >> s.scene >> s.algorithm
          >> s.seed >> job.tuning >> count;
    require(!input.fail() && s.width > 0 && s.width <= 16384 &&
                s.height > 0 && s.height <= 16384 && count > 0 && count <= s.height,
            "Invalid image size");
    constexpr int sample_limit = 1048576;
    require(sample_offset >= 0 && sample_offset < sample_limit &&
                s.samples >= 1 && s.samples <= sample_limit - sample_offset,
            "Invalid sample range");
    s.sample_offset = sample_offset;
    require(s.depth >= 1 && s.depth <= 64 &&
                s.scene >= 0 && s.scene <= render_detail::mesh_scene &&
                s.algorithm >= 0 && s.algorithm <= 1,
            "Invalid renderer parameters");
    job.rows.resize(count);
    int last = -1;
    for (auto& row : job.rows) {
        input >> row;
        require(!input.fail() && row > last && row < s.height, "Invalid row sequence");
        last = row;
    }
    if (s.scene == render_detail::custom_scene) {
        job.geometry = std::make_unique<render_detail::Geometry>();
        s.custom = render_detail::read_scene(input, s.width, s.height, *job.geometry);
    } else if (s.scene == render_detail::mesh_scene) {
        s.custom = render_detail::read_mesh_view(input, s.width, s.height, mesh);
    }
    job.pixels.resize(static_cast<std::size_t>(s.width) * count);
    return job;
}

// Keep device contexts and threads alive across trials. Only the render command
// is timed. Binary pixels are read separately after the coordinator stops its clock.
template <class Backend>
int serve(int argc, char** argv) {
    try {
#ifdef _WIN32
        _setmode(_fileno(stdin), _O_BINARY);
        _setmode(_fileno(stdout), _O_BINARY);
#endif
        std::ios::sync_with_stdio(false);
        std::cin.tie(nullptr);
        require(argc == 2, "Expected a device index or --list");
        if (std::string(argv[1]) == "--list") {
            Backend::list();
            return 0;
        }
        Backend backend(std::stoi(argv[1]));
        std::cout << "READY 3 " << backend.description() << std::endl;
        Job job;
        render_detail::SceneView mesh{};
        bool rendered = false;
        std::string line;
        while (std::getline(std::cin, line)) {
            std::istringstream input(line);
            std::string command;
            input >> command;
            if (command == "quit") {
                break;
            }
            if (command == "mesh") {
                const int count = render_detail::read_mesh_count(input);
                // Discard any pointers into the previous cache before replacement.
                job = Job{};
                rendered = false;
                mesh = backend.load_mesh(std::cin, count);
                std::cout << "OK" << std::endl;
            } else if (command == "prepare" || command == "prepare_range") {
                int sample_offset = 0;
                if (command == "prepare_range") {
                    input >> sample_offset;
                    require(!input.fail(), "Expected a sample offset");
                }
                job = read_job(input, mesh, sample_offset);
                backend.prepare(job);
                rendered = false;
                std::cout << "OK" << std::endl;
            } else if (command == "render") {
                int iterations = 0;
                input >> iterations;
                require(!job.rows.empty() && iterations > 0 && iterations <= 100000,
                        "Invalid render request");
                using Clock = std::chrono::steady_clock;
                const auto start = Clock::now();
                for (int i = 0; i < iterations; ++i) {
                    backend.render(job);
                }
                const auto duration = Clock::now() - start;
                const double ms = std::chrono::duration<double, std::milli>(duration).count();
                rendered = true;
                std::cout << "DONE " << std::setprecision(12) << ms << std::endl;
            } else if (command == "read") {
                require(rendered, "Render an image first");
                const auto bytes = job.pixels.size() * sizeof(Pixel);
                std::cout.write(reinterpret_cast<const char*>(job.pixels.data()), bytes);
                std::cout.flush();
            } else {
                throw std::runtime_error("Unknown command");
            }
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "Worker error: " << error.what() << '\n';
        return 1;
    }
}

}  // namespace gfxhpc
