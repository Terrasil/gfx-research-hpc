#include "geometry.hpp"
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <mpi.h>
#include <numeric>
#include <random>
#include <string>

using namespace scene;
namespace fs = std::filesystem;
constexpr int capacity = 4096, bins = 21;
constexpr double budget = 0.25, band = 0.05;
constexpr double edgeMass = 4 * std::numbers::pi * radius * band;
constexpr double farP = (budget - edgeMass) / (1 - edgeMass);
static_assert(farP > 0);
enum Mode {
    local64,
    full64,
    full16,
    full36,
    full49,
    uniform,
    edge,
    pilot,
    proxy,
    bounds36,
    bounds64,
    localBounds64,
    countModes
};
constexpr std::array names{"local64", "full64", "full16", "full36",   "full49",   "uniform",
                           "edge",    "pilot",  "proxy",  "bounds36", "bounds64", "localBounds64"};
constexpr std::array scenes{"panel", "bars"};
constexpr int grid(Mode m) {
    return m == full16 ? 4 : (m == full36 || m == bounds36) ? 6 : m == full49 ? 7 : 8;
}
constexpr int spp(Mode m) {
    return grid(m) * grid(m);
}
constexpr bool remote(Mode m) {
    return m != local64 && m != localBounds64 && m != proxy;
}

// These conservative radii are extra metadata supplied by the scene owner.
// Each vertex radius is in [.262, .338]. Every polygon edge stays outside
// .262*cos(pi/32) > .25. The interior bound is disabled in the bars scene.
// A stratum never reaches a second aperture, even across a cell boundary.
template <int n> int classify(Point c, int ix, int iy, bool bars) {
    constexpr double half = span / (2 * n);
    constexpr double lower = .25 - 1e-6, upper = .35 + 1e-6;
    double x = std::abs(c.x - std::floor(c.x) - .5 + span * ((ix + .5) / n - .5));
    double y = std::abs(c.y - std::floor(c.y) - .5 + span * ((iy + .5) / n - .5));
    double dx = std::max(0., x - half), dy = std::max(0., y - half);
    if (dx * dx + dy * dy > upper * upper)
        return 0;
    if (!bars && (x + half) * (x + half) + (y + half) * (y + half) < lower * lower)
        return 1;
    return -1;
}

struct Record {
    Image image{};
    long requests = 0, messages = 0;
    double ms = 0;
};
struct RNG {
    std::mt19937 engine;
    double operator()() { return (double(engine()) + 0.5) * 0x1p-32; }
};
int bin(double d) {
    return std::clamp(int((d + radius) * 40), 0, bins - 1);
}
struct Batch {
    std::array<Query, capacity> q;
    std::array<std::uint8_t, capacity> result;
    std::array<int, capacity> pixel;
    std::array<double, capacity> weight;
    std::array<int, capacity> approx;
    int n = 0, limit = capacity;
    void send(Record &r) {
        for (int start = 0; start < n; start += limit) {
            int length = std::min(n - start, limit);
            MPI_Send(q.data() + start, 2 * length, MPI_FLOAT, 1, 1, MPI_COMM_WORLD);
            MPI_Recv(result.data() + start, length, MPI_UINT8_T, 1, 2, MPI_COMM_WORLD, MPI_STATUS_IGNORE);
            r.requests += length;
            r.messages += 2;
        }
    }
    void flush(Record &r) {
        if (!n)
            return;
        send(r);
        for (int i = 0; i < n; ++i)
            r.image[pixel[i]] += (int(result[i]) - approx[i]) * weight[i];
        n = 0;
    }
};
void serve(const Geometry &g, Batch &b) {
    for (;;) {
        MPI_Status status;
        MPI_Recv(b.q.data(), 2 * capacity, MPI_FLOAT, 0, 1, MPI_COMM_WORLD, &status);
        int n;
        MPI_Get_count(&status, MPI_FLOAT, &n);
        if (n == 0)
            return;
        for (int i = 0; i < n / 2; ++i)
            b.result[i] = g.visible(b.q[i]);
        MPI_Send(b.result.data(), n / 2, MPI_UINT8_T, 0, 2, MPI_COMM_WORLD);
    }
}

// One paid pilot batch per frame. Use only signed distance, with no access to
// the detailed shape. Choose p proportional to RMS residual, bounded away from 0.
std::array<double, bins> calibrate(int seed, Batch &b, Record &r) {
    RNG rng{std::mt19937(1000001u + seed)};
    b.n = capacity;
    for (auto &q : b.q)
        q = {float(nx * rng()), float(ny * rng())};
    b.send(r);
    b.n = 0;
    std::array<double, bins> p{}, err{}, n{}, mass{};
    for (int k = 0; k < capacity; ++k) {
        double d = sdf(b.q[k]);
        int j = bin(d);
        err[j] += ((d < 0) != bool(b.result[k]));
        n[j] += 1;
    }
    for (int j = 0; j < bins; ++j) {
        mass[j] = j == bins - 1 ? 1 - std::numbers::pi * 0.25 : std::numbers::pi * (2 * j + 1) / 1600;
        err[j] = std::sqrt((err[j] + 0.5) / (n[j] + 1)); // regularize unobserved errors
    }
    const double target = budget - double(capacity) / (pixels * 64);
    double lo = 0, hi = 1000;
    for (int i = 0; i < 48; ++i) {
        double scale = (lo + hi) * 0.5, sum = 0;
        for (int j = 0; j < bins; ++j) {
            p[j] = std::clamp(scale * err[j], 0.025, 1.0);
            sum += mass[j] * p[j];
        }
        if (sum < target)
            lo = scale;
        else
            hi = scale;
    }
    return p;
}

template <Mode mode> void render(int seed, const Geometry &g, Batch &b, Record &r) {
    constexpr int n = grid(mode);
    RNG light{std::mt19937(300001u + seed)}, pick{std::mt19937(700001u + seed)};
    std::array<double, bins> rates{};
    if constexpr (mode == pilot)
        rates = calibrate(seed, b, r);
    for (int k = 0; k < pixels; ++k) {
        auto c = center(k);
        for (int iy = 0; iy < n; ++iy)
            for (int ix = 0; ix < n; ++ix) {
                if constexpr (mode == bounds36 || mode == bounds64 || mode == localBounds64) {
                    int fixed = classify<n>(c, ix, iy, g.bars);
                    if (fixed >= 0) {
                        r.image[k] += fixed;
                        // Align every remaining jitter draw to the exact baseline.
                        light.engine.discard(2);
                        continue;
                    }
                }
                Query q{float(c.x + span * ((ix + light()) / n - 0.5)),
                        float(c.y + span * ((iy + light()) / n - 0.5))};
                if constexpr (mode == local64 || mode == localBounds64) {
                    r.image[k] += g.visible(q);
                } else {
                    double prob = 1;
                    int a = 0;
                    if constexpr (mode == uniform || mode == edge || mode == pilot || mode == proxy) {
                        const double d = sdf(q);
                        a = (d < 0);
                        r.image[k] += a;
                        if constexpr (mode == proxy)
                            continue;
                        if constexpr (mode == uniform)
                            prob = budget;
                        if constexpr (mode == edge)
                            prob = std::abs(d) <= band ? 1.0 : farP;
                        if constexpr (mode == pilot)
                            prob = rates[bin(d)];
                        if (pick() >= prob)
                            continue;
                    }
                    int j = b.n++;
                    b.q[j] = q;
                    b.pixel[j] = k;
                    b.weight[j] = 1 / prob;
                    b.approx[j] = a;
                    if (b.n == b.limit)
                        b.flush(r);
                }
            }
    }
    b.flush(r);
    for (double &x : r.image)
        x /= (n * n);
}
constexpr std::array funcs{render<local64>, render<full64>,   render<full16>,   render<full36>,
                           render<full49>,  render<uniform>,  render<edge>,     render<pilot>,
                           render<proxy>,   render<bounds36>, render<bounds64>, render<localBounds64>};
Record trial(int rank, int seed, Mode m, const Geometry &g, Batch &b) {
    Record r;
    MPI_Barrier(MPI_COMM_WORLD);
    double begin = MPI_Wtime();
    if (rank == 0) {
        funcs[m](seed, g, b, r);
        if (remote(m)) {
            MPI_Send(nullptr, 0, MPI_FLOAT, 1, 1, MPI_COMM_WORLD);
            ++r.messages;
        }
    } else if (remote(m))
        serve(g, b);
    double t = (MPI_Wtime() - begin) * 1000;
    MPI_Reduce(&t, &r.ms, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    return r;
}

std::ofstream file(const fs::path &out) {
    std::ofstream f;
    f.exceptions(std::ios::badbit | std::ios::failbit);
    f.open(out);
    f << std::setprecision(16);
    return f;
}
void save(const fs::path &out, const std::string &name, const Image &img) {
    auto f = file(out / (name + ".csv"));
    for (int k = 0; k < pixels; ++k)
        f << img[k] << (k % width == width - 1 ? '\n' : ',');
    f.close();
}
void report(int s, int seed, const Image &ref, const std::array<Record, countModes> &data, std::ofstream &csv,
            const fs::path &out) {
    if (data[local64].image != data[full64].image)
        throw std::runtime_error("local/remote mismatch");
    if (data[bounds64].image != data[full64].image || data[bounds36].image != data[full36].image ||
        data[localBounds64].image != data[full64].image)
        throw std::runtime_error("incorrect visibility bound");
    if (s == 0 && data[edge].image != data[full64].image)
        throw std::runtime_error("unexpected off-band error");
    if (seed == 1)
        save(out, std::string(scenes[s]) + "_reference", ref);
    for (int m = 0; m < countModes; ++m) {
        const auto &r = data[m];
        if (seed == 1)
            save(out, std::string(scenes[s]) + "_" + names[m], r.image);
        double se = 0, err = 0, ds = 0, de = 0;
        for (int k = 0; k < pixels; ++k) {
            double e = r.image[k] - ref[k], d = r.image[k] - data[full64].image[k];
            se += e * e;
            err += e;
            ds += d * d;
            de += d;
        }
        auto [mn, mx] = std::minmax_element(r.image.begin(), r.image.end());
        csv << scenes[s] << ',' << seed << ',' << names[m] << ',' << spp(Mode(m)) << ',' << r.requests << ','
            << r.messages << ',' << r.requests * 9 << ',' << r.ms << ',' << se / pixels << ',' << err / pixels
            << ',' << ds / pixels << ',' << de / pixels << ',' << *mn << ',' << *mx << '\n';
    }
}
int main(int argc, char **argv) {
    MPI_Init(&argc, &argv);
    int rank, size;
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &size);
    try {
        if (size != 2)
            throw std::runtime_error("start with mpirun -np 2");
        fs::path out = argc > 1 ? argv[1] : "results";
        const int trials = argc > 2 ? std::stoi(argv[2]) : 32;
        if (trials < 1 || trials > 10000)
            throw std::runtime_error("bad trial count");
        std::ofstream csv;
        if (!rank) {
            fs::create_directories(out);
            csv = file(out / "raw.csv");
            csv << "scene,seed,method,spp,requests,messages,bytes,ms,mse,bias,delta_mse,delta_bias,min,max\n";
        }
        Batch buf;
        buf.limit = argc > 3 ? std::stoi(argv[3]) : capacity;
        if (buf.limit < 1 || buf.limit > capacity)
            throw std::runtime_error("batch limit 1..4096");
        std::mt19937 order_rng(12345);
        for (int s = 0; s < 2; ++s) {
            const Geometry g(s != 0);
            Image ref{};
            if (!rank)
                ref = g.reference();
            for (int seed = 0; seed <= trials; ++seed) {
                std::array<Record, countModes> data;
                std::array<int, countModes> order;
                std::iota(order.begin(), order.end(), 0);
                if (!rank)
                    std::shuffle(order.begin(), order.end(), order_rng);
                MPI_Bcast(order.data(), countModes, MPI_INT, 0, MPI_COMM_WORLD);
                for (int m : order)
                    data[m] = trial(rank, seed, Mode(m), g, buf);
                if (!rank && seed > 0)
                    report(s, seed, ref, data, csv, out);
            }
            if (!rank)
                std::cout << scenes[s] << " completed, " << trials << " trials + warm-up\n";
        }
        if (!rank)
            csv.close();
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        MPI_Abort(MPI_COMM_WORLD, 1);
    }
    MPI_Finalize();
}
