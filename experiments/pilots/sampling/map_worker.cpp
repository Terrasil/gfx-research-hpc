// Experimental CPU worker. Uses the project's camera, BVH, sampler and integrator.
#include "protocol.hpp"

#include <algorithm>
#include <atomic>
#include <thread>

namespace gfxhpc {

using SampleMap = std::vector<std::uint8_t>;

SampleMap read_map(std::istream& stream, const Job& job) {
    require(!job.rows.empty(), "Prepare a frame before sending a map");
    const auto& s = job.settings;
    SampleMap counts(static_cast<std::size_t>(s.width) * s.height);
    stream.read(reinterpret_cast<char*>(counts.data()), counts.size());
    require(stream.good(), "Truncated sample map");
    for (const int count : counts) {
        require(count <= 1048576 - s.sample_offset,
                "Invalid sample count or offset");
    }
    return counts;
}

enum class Schedule { dynamic, cyclic, weighted };
constexpr std::size_t tile = 16;

std::vector<std::vector<std::size_t>> assign_tiles(const Job& job, const SampleMap& counts) {
    // Greedy assignment by decreasing number of camera paths. No ray costs known.
    std::vector<std::pair<int, std::size_t>> work;
    const auto width = static_cast<std::size_t>(job.settings.width);
    for (std::size_t first = 0; first < job.pixels.size(); first += tile) {
        int paths = 0;
        for (auto i = first; i < std::min(first + tile, job.pixels.size()); ++i) {
            paths += counts[job.rows[i / width] * width + i % width];
        }
        work.emplace_back(-paths, first);
    }
    std::sort(work.begin(), work.end());
    std::vector<std::vector<std::size_t>> tasks(job.tuning);
    std::vector<std::uint64_t> loads(job.tuning);
    for (const auto& entry : work) {
        auto slot = std::min_element(loads.begin(), loads.end());
        tasks[slot - loads.begin()].push_back(entry.second);
        *slot += static_cast<std::uint64_t>(-entry.first);
    }
    return tasks;
}

void render_frame(Job& job, const SampleMap& counts, Schedule schedule) {
    std::atomic<std::size_t> next{0};
    const auto size = job.pixels.size();
    std::vector<std::vector<std::size_t>> tasks;
    if (schedule == Schedule::weighted) {
        require(!counts.empty(), "Weighted scheduling requires a map");
        tasks = assign_tiles(job, counts);
    }
    const auto work = [&](int worker) {
        auto settings = job.settings;
        const auto width = static_cast<std::size_t>(settings.width);
        auto draw_tile = [&](std::size_t first) {
            const auto end = std::min(first + tile, size);
            for (auto i = first; i < end; ++i) {
                const int x = static_cast<int>(i % width);
                const int y = job.rows[i / width];
                if (!counts.empty()) {
                    settings.samples = counts[y * width + x];
                }
                // Zero marks a pixel already finished by the first sampling pass.
                job.pixels[i] = settings.samples == 0 ? Pixel{} : render_pixel(settings, x, y);
            }
        };
        if (schedule == Schedule::weighted) {
            for (auto first : tasks[worker]) {
                draw_tile(first);
            }
        } else if (schedule == Schedule::cyclic) {
            for (auto first = tile * worker; first < size; first += tile * job.tuning) {
                draw_tile(first);
            }
        } else {
            for (;;) {
                const auto first = next.fetch_add(tile, std::memory_order_relaxed);
                if (first >= size) {
                    break;
                }
                draw_tile(first);
            }
        }
    };

    // The calling thread is one of the requested workers.
    std::vector<std::thread> threads;
    threads.reserve(job.tuning - 1);
    try {
        for (int i = 1; i < job.tuning; ++i) {
            threads.emplace_back(work, i);
        }
        work(0);
    } catch (...) {
        for (auto& thread : threads) {
            thread.join();
        }
        throw;
    }
    for (auto& thread : threads) {
        thread.join();
    }
}

void run_worker() {
    render_detail::Geometry geometry;
    render_detail::SceneView mesh{};
    Job job;
    SampleMap counts;
    bool rendered = false;
    Schedule schedule = Schedule::dynamic;
    std::cout << "READY 3 CPU, per-pixel sample map" << std::endl;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream input(line);
        std::string command;
        input >> command;
        if (command == "quit") {
            return;
        }
        if (command == "mesh") {
            const auto count = render_detail::read_mesh_count(input);
            job = {};
            mesh = {};
            geometry = {};
            counts.clear();
            geometry = render_detail::read_mesh(std::cin, count);
            geometry.bind(mesh);
        } else if (command == "prepare" || command == "prepare_range") {
            int offset = 0;
            if (command == "prepare_range") {
                input >> offset;
                require(!input.fail(), "Expected an offset");
            }
            job = read_job(input, mesh, offset);
            require(job.tuning >= 1 && job.tuning <= 1024, "Invalid thread count");
            counts.clear();
            schedule = Schedule::dynamic;
        } else if (command == "map" || command == "cyclic" || command == "weighted") {
            if (command == "cyclic") {
                schedule = Schedule::cyclic;
            } else if (command == "weighted") {
                schedule = Schedule::weighted;
            }
            counts = read_map(std::cin, job);
        } else if (command == "render") {
            int iterations = 0;
            input >> iterations;
            require(!job.rows.empty() && iterations > 0 && iterations <= 100000,
                    "Invalid render request");
            using Clock = std::chrono::steady_clock;
            const auto start = Clock::now();
            for (int i = 0; i < iterations; ++i) {
                render_frame(job, counts, schedule);
            }
            const auto elapsed = Clock::now() - start;
            const double ms = std::chrono::duration<double, std::milli>(elapsed).count();
            rendered = true;
            std::cout << "DONE " << std::setprecision(12) << ms << std::endl;
            continue;
        } else if (command == "read") {
            require(rendered, "Render an image first");
            const auto bytes = job.pixels.size() * sizeof(Pixel);
            std::cout.write(reinterpret_cast<const char*>(job.pixels.data()), bytes);
            std::cout.flush();
            continue;
        } else {
            throw std::runtime_error("Unknown command");
        }
        rendered = false;
        std::cout << "OK" << std::endl;
    }
}

}  // namespace gfxhpc

int main(int argc, char** argv) {
    try {
#ifdef _WIN32
        _setmode(_fileno(stdin), _O_BINARY);
        _setmode(_fileno(stdout), _O_BINARY);
#endif
        std::ios::sync_with_stdio(false);
        std::cin.tie(nullptr);
        gfxhpc::require(argc == 2, "Expected CPU device 0 or --list");
        if (std::string(argv[1]) == "--list") {
            std::cout << "0 CPU, per-pixel sample map\n";
            return 0;
        }
        gfxhpc::require(std::string(argv[1]) == "0", "Only CPU 0 is available");
        gfxhpc::run_worker();
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Map worker error: " << e.what() << '\n';
        return 1;
    }
}
