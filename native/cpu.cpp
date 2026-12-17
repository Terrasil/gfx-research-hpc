#include "protocol.hpp"

#include <atomic>
#include <condition_variable>
#include <mutex>
#include <thread>

namespace gfxhpc {

class CpuBackend {
public:
    explicit CpuBackend(int device) {
        require(device == 0, "The CPU backend exposes a single logical device");
    }

    ~CpuBackend() {
        shutdown();
    }

    static std::string description() {
        return "CPU, hardware threads=" + std::to_string(std::thread::hardware_concurrency());
    }

    static void list() {
        std::cout << "0 " << description() << '\n';
    }

    render_detail::SceneView load_mesh(std::istream& input, int count) {
        // Release the previous scene first, even when replacing a very large mesh.
        mesh_ = {};
        mesh_ = render_detail::read_mesh(input, count);
        render_detail::SceneView view{};
        mesh_.bind(view);
        return view;
    }

    void prepare(const Job& job) {
        require(job.tuning > 0 && job.tuning <= 1024, "Invalid thread count");
        if (static_cast<int>(workers_.size()) == job.tuning) {
            return;
        }
        shutdown();
        stopping_ = false;
        generation_ = 0;
        for (int index = 0; index < job.tuning; ++index) {
            workers_.emplace_back(&CpuBackend::worker_loop, this);
        }
    }

    void render(Job& job) {
        std::unique_lock lock(mutex_);
        job_ = &job;
        next_row_.store(0, std::memory_order_relaxed);
        pending_ = workers_.size();
        ++generation_;
        ready_.notify_all();
        finished_.wait(lock, [this] { return pending_ == 0; });
        job_ = nullptr;
    }

private:
    void shutdown() {
        {
            std::lock_guard lock(mutex_);
            stopping_ = true;
        }
        ready_.notify_all();
        for (auto& worker : workers_) {
            worker.join();
        }
        workers_.clear();
    }

    void worker_loop() {
        std::uint64_t seen = 0;
        std::unique_lock lock(mutex_);
        while (true) {
            ready_.wait(lock, [this, seen] { return stopping_ || seen != generation_; });
            if (stopping_) {
                return;
            }
            seen = generation_;
            auto& current = *job_;
            lock.unlock();
            render_rows(current);
            lock.lock();
            if (--pending_ == 0) {
                finished_.notify_one();
            }
        }
    }

    void render_rows(Job& job) {
        const auto& settings = job.settings;
        while (true) {
            const auto index = next_row_.fetch_add(1, std::memory_order_relaxed);
            if (index >= job.rows.size()) {
                return;
            }
            auto* output = job.pixels.data() + index * settings.width;
            for (int x = 0; x < settings.width; ++x) {
                output[x] = render_pixel(settings, x, job.rows[index]);
            }
        }
    }

    render_detail::Geometry mesh_;
    std::vector<std::thread> workers_;
    std::mutex mutex_;
    std::condition_variable ready_;
    std::condition_variable finished_;
    std::uint64_t generation_ = 0;
    std::size_t pending_ = 0;
    bool stopping_ = false;
    Job* job_ = nullptr;
    std::atomic<std::size_t> next_row_{0};
};

}  // namespace gfxhpc

int main(int argc, char** argv) {
    return gfxhpc::serve<gfxhpc::CpuBackend>(argc, argv);
}
