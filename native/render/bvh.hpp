#pragma once

#include "custom_scene.hpp"

#include <algorithm>
#include <array>
#include <limits>
#include <utility>
#include <vector>

namespace gfxhpc::render_detail {

inline Vec3 lower_corner(Vec3 a, Vec3 b) {
    return {std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)};
}

inline Vec3 upper_corner(Vec3 a, Vec3 b) {
    return {std::max(a.x, b.x), std::max(a.y, b.y), std::max(a.z, b.z)};
}

inline Bounds bounds_of(const Primitive& object) {
    if (object.is_sphere()) {
        const Vec3 delta{object.radius, object.radius, object.radius};
        return {object.a - delta, object.a + delta};
    }
    return {
        lower_corner(object.a, lower_corner(object.b, object.c)),
        upper_corner(object.a, upper_corner(object.b, object.c))
    };
}

inline Vec3 center(const Bounds& box) {
    return box.lower * 0.5f + box.upper * 0.5f;
}

inline float component(Vec3 v, int axis) {
    return axis == 0 ? v.x : (axis == 1 ? v.y : v.z);
}

inline int longest_axis(const Bounds& bounds) {
    const Vec3 size = bounds.upper - bounds.lower;
    if (size.x >= size.y && size.x >= size.z) {
        return 0;
    }
    return size.y >= size.z ? 1 : 2;
}

inline Bounds merged(Bounds a, Bounds b) {
    return {lower_corner(a.lower, b.lower), upper_corner(a.upper, b.upper)};
}

// Each bin summarizes both actual extents and the centers used for partitioning.
struct Region {
    Bounds bounds{};
    Bounds centers{};
    int count = 0;

    void include(const Region& other) {
        if (other.count == 0) {
            return;
        }
        if (count == 0) {
            *this = other;
            return;
        }
        bounds = merged(bounds, other.bounds);
        centers = merged(centers, other.centers);
        count += other.count;
    }

    void include(const Primitive& object) {
        const Bounds box = bounds_of(object);
        const Vec3 point = center(box);
        include(Region{box, {point, point}, 1});
    }

    double cost() const {
        const Vec3 size = bounds.upper - bounds.lower;
        const double x = size.x;
        const double y = size.y;
        const double z = size.z;
        return count * (x * y + y * z + z * x);
    }
};

struct BinIndex {
    static constexpr int count = 16;
    int axis;
    float start;
    float extent;

    explicit BinIndex(const Bounds& centers)
        : axis(longest_axis(centers)),
          start(component(centers.lower, axis)),
          extent(component(centers.upper, axis) - start) {}

    int operator()(const Primitive& object) const {
        const float value = component(center(bounds_of(object)), axis);
        const float position = (value - start) / extent;
        return std::clamp(static_cast<int>(position * count), 0, count - 1);
    }
};

struct Split {
    int boundary = 0;
    Region left;
    Region right;
};

// Evaluate the surface area heuristic at the bin boundaries. Limiting imbalance
// bounds the total number of passes over the primitives even on skewed input.
inline Split find_split(const Primitive* first, int count, const BinIndex& index) {
    if (index.extent <= 0 || !std::isfinite(index.extent)) {
        return {};
    }
    std::array<Region, BinIndex::count> bins{};
    for (int i = 0; i < count; ++i) {
        bins[index(first[i])].include(first[i]);
    }

    auto suffix = bins;
    for (int i = BinIndex::count - 2; i > 0; --i) {
        suffix[i].include(suffix[i + 1]);
    }

    const int min_count = std::max(2, (count + 15) / 16);
    double best_cost = std::numeric_limits<double>::infinity();
    Split best;
    Region left;
    for (int i = 1; i < BinIndex::count; ++i) {
        left.include(bins[i - 1]);
        const Region& right = suffix[i];
        if (left.count < min_count || right.count < min_count) {
            continue;
        }
        const double cost = left.cost() + right.cost();
        if (cost < best_cost) {
            best_cost = cost;
            best = {i, left, right};
        }
    }
    return best;
}

struct Geometry {
    std::vector<Primitive> objects;
    std::vector<Node> nodes;

    void build() {
        nodes.clear();
        if (objects.empty()) {
            return;
        }
        // Every non-root leaf has at least two objects. The tree therefore
        // needs at most one node per object. Avoid reallocating large buffers.
        nodes.reserve(objects.size());
        append_subtree(0, region(0, static_cast<int>(objects.size())));
    }

    void bind(SceneView& scene) const {
        scene.nodes = nodes.data();
        scene.objects = objects.data();
        scene.node_count = static_cast<int>(nodes.size());
    }

private:
    Region region(int first, int end) const {
        Region result;
        for (int i = first; i < end; ++i) {
            result.include(objects[i]);
        }
        return result;
    }

    Split partition(int first, const Region& area) {
        const int end = first + area.count;
        const BinIndex index(area.centers);
        Split split = find_split(objects.data() + first, area.count, index);
        if (!split.boundary) {
            // Coincident centers or a single outlier. Halve the deterministic
            // input order without allocating or sorting another array.
            const int middle = first + area.count / 2;
            split.left = region(first, middle);
            split.right = region(middle, end);
            return split;
        }

        int next = first;
        for (int i = first; i < end; ++i) {
            if (index(objects[i]) < split.boundary) {
                if (next != i) {
                    std::swap(objects[next], objects[i]);
                }
                ++next;
            }
        }
        return split;
    }

    void append_subtree(int first, const Region& area) {
        constexpr int leaf_size = 4;
        constexpr Vec3 padding{surface_offset, surface_offset, surface_offset};
        const Bounds bounds{area.bounds.lower - padding, area.bounds.upper + padding};
        const int index = static_cast<int>(nodes.size());
        if (area.count <= leaf_size) {
            nodes.push_back({bounds, index + 1, first, area.count});
            return;
        }

        nodes.push_back({bounds, 0, 0, 0});
        const Split split = partition(first, area);
        append_subtree(first, split.left);
        append_subtree(first + split.left.count, split.right);
        nodes[index].escape = static_cast<int>(nodes.size());
    }
};

}  // namespace gfxhpc::render_detail
