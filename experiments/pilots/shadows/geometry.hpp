#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <numbers>
#include <stdexcept>
#include <vector>

namespace scene {
constexpr int nx = 6, ny = 4, side = 16, width = nx * side, height = ny * side, pixels = width * height;
constexpr double span = 0.25, radius = 0.30;
constexpr double barX = 0.035, barY = 0.20;
struct Point {
    double x, y;
};
struct Query {
    float x, y;
};
static_assert(sizeof(Query) == 8);
using Image = std::array<double, pixels>;
using Poly = std::vector<Point>;

// A uniformly sampled square light projects to a square of side span on z=1.
// End points in the z=0 and z=2 planes need not travel over MPI.
inline Point center(int k) {
    return {(k % width + 0.5) / side, (k / width + 0.5) / side};
}
inline double sdf(Query q) {
    double x = q.x - std::floor(q.x) - 0.5, y = q.y - std::floor(q.y) - 0.5;
    return std::sqrt(x * x + y * y) - radius; // signed distance to the proxy aperture rim
}

// Independent integration by clipping the actual polygon to the light footprint.
inline double overlap(Poly p, Point c) {
    for (auto n : {Point{1, 0}, Point{-1, 0}, Point{0, 1}, Point{0, -1}}) {
        if (p.empty())
            return 0;
        auto proj = [&](Point a) { return (a.x - c.x) * n.x + (a.y - c.y) * n.y - span / 2; };
        Poly result;
        Point a = p.back();
        for (Point b : p) {
            double u = proj(a), v = proj(b);
            if ((u <= 0) != (v <= 0)) {
                double t = u / (u - v);
                result.push_back({a.x + t * (b.x - a.x), a.y + t * (b.y - a.y)});
            }
            if (v <= 0)
                result.push_back(b);
            a = b;
        }
        p = std::move(result);
    }
    if (p.size() < 3)
        return 0;
    double area = 0;
    Point a = p.back();
    for (Point b : p) {
        area += a.x * b.y - a.y * b.x;
        a = b;
    }
    return std::abs(area) * 0.5;
}

struct Aperture {
    static constexpr int bins = 32;
    struct Edge {
        Point a, b;
        double dxdy;
    };
    Poly poly;
    std::array<std::vector<Edge>, bins> rows;
    static int bin(double y) { return std::clamp(int((y + 0.5) * bins), 0, bins - 1); }
    void build(int k) {
        // Fixed noncircular shape, different for every opening.
        for (int i = 0; i < 32; ++i) {
            double phi = 2 * std::numbers::pi * i / 32;
            double r = radius + 0.024 * std::sin(3 * phi + 0.45 * k) + 0.010 * std::cos(7 * phi - 1.1 * k) +
                       0.004 * std::sin(11 * phi + 0.39 * k);
            poly.push_back({r * std::cos(phi), r * std::sin(phi)});
        }
        auto a = poly.back();
        for (auto b : poly) {
            if (b.y != a.y)
                for (int j = bin(std::min(a.y, b.y)); j <= bin(std::max(a.y, b.y)); ++j)
                    rows[j].push_back({a, b, (b.x - a.x) / (b.y - a.y)});
            a = b;
        }
    }
    bool inside(double x, double y) const {
        bool hit = false;
        for (const auto &e : rows[bin(y)])
            if ((e.a.y > y) != (e.b.y > y) && x < e.a.x + (y - e.a.y) * e.dxdy)
                hit = !hit;
        return hit;
    }
};
struct Geometry {
    std::array<Aperture, nx * ny> holes;
    bool bars;
    explicit Geometry(bool b) : bars(b) {
        for (int k = 0; k < nx * ny; ++k)
            holes[k].build(k);
    }
    bool visible(Query q) const {
        int i = int(std::floor(q.x)), j = int(std::floor(q.y));
        if (i < 0 || j < 0 || i >= nx || j >= ny)
            return false;
        double x = q.x - (i + 0.5), y = q.y - (j + 0.5);
        if (bars && std::abs(x) < barX && std::abs(y) < barY)
            return false;
        return holes[j * nx + i].inside(x, y);
    }
    Image reference() const {
        Image out{};
        auto length = [](double t, double h) {
            return std::max(0., std::min(t + span / 2, h) - std::max(t - span / 2, -h));
        };
        // Every opening lies within radius 0.338. With footprint half-width 0.125
        // a pixel centered in one cell cannot see an opening of a neighboring cell.
        for (int k = 0; k < pixels; ++k) {
            Point c = center(k);
            int i = int(c.x), j = int(c.y);
            c.x -= i + 0.5;
            c.y -= j + 0.5;
            double area = overlap(holes[j * nx + i].poly, c);
            if (bars)
                area -= length(c.x, barX) * length(c.y, barY);
            out[k] = area / (span * span);
            if (out[k] < -1e-10 || out[k] > 1 + 1e-10)
                throw std::runtime_error("invalid reference");
        }
        return out;
    }
};
} // namespace scene
