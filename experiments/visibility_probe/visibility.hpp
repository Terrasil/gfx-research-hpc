#pragma once
// CPU test of shadow visibility only. Both partitions remain resident for verification.
#include "render/scene_input.hpp"
#include "render/render.hpp"

#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

using namespace gfxhpc::render_detail;
using Count = std::uint64_t;
using Pair = std::array<int, 2>;

inline void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

// Walk one complete subtree without rebasing its escape or object indices.
template<bool any_hit>
Hit subtree(const SceneView& scene, int root, const Ray& ray, float limit) {
    Hit hit{limit, {}, {}};
    const int end = scene.nodes[root].escape;
    for (int i = root; i < end;) {
        const auto& node = scene.nodes[i];
        if (!intersects(ray, node.bounds, hit.distance)) {
            i = node.escape;
            continue;
        }
        for (int k = 0; k < node.count; ++k) {
            intersect_object(ray, scene.objects[node.first + k], hit);
            if (any_hit && hit.distance < limit) return hit;
        }
        ++i;
    }
    return hit;
}

struct Box {
    Bounds bounds;
    int escape; // A leaf jumps exactly one slot. No triangle data in a proxy.
};

struct Proxy {
    std::vector<Box> boxes;

    void copy(const Node* nodes, int i, int depth) {
        const auto slot = boxes.size();
        boxes.push_back({nodes[i].bounds, 0});
        if (depth && nodes[i].count == 0) {
            copy(nodes, i + 1, depth - 1);
            copy(nodes, nodes[i + 1].escape, depth - 1);
        }
        boxes[slot].escape = static_cast<int>(boxes.size());
    }

    bool possible(const Ray& r, float limit, Count& tests) const {
        for (int i = 0; i < static_cast<int>(boxes.size());) {
            const auto& box = boxes[i];
            ++tests;
            if (!intersects(r, box.bounds, limit)) i = box.escape;
            else if (box.escape == i + 1) return true;
            else ++i;
        }
        return false;
    }
};

template<class F>
void primary(const SceneView& scene, Pair roots, Count& hits, const Ray& ray, F shadow) {
    const auto hit = trace_custom(ray, scene, far_plane);
    if (hit.distance == far_plane) return;
    ++hits;
    const float left = subtree<false>(scene, roots[0], ray, far_plane).distance;
    const float right = subtree<false>(scene, roots[1], ray, far_plane).distance;
    require(hit.distance == std::min(left, right), "Inconsistent first hit");
    const int owner = left <= right ? 0 : 1;
    const auto point = ray.at(hit.distance);
    // Follow render.hpp::point_lighting including its finite shadow segment.
    for (int i = 0; i < scene.light_count; ++i) {
        const auto delta = scene.lights[i].position - point;
        const float projection = dot(hit.normal, delta);
        const float squared = dot(delta, delta);
        if (!(projection > 0 && squared > 0 && squared <= FLT_MAX)) continue;
        const auto origin = point + hit.normal * fminf(surface_offset, 0.5f * projection);
        const auto segment = scene.lights[i].position - origin;
        const float length = sqrtf(dot(segment, segment));
        if (!(length > 0 && length <= FLT_MAX)) continue;
        shadow(owner, Ray{origin, segment * (1.0f / length)},
               length - fminf(surface_offset, length * 0.25f));
    }
}
