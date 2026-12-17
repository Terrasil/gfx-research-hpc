#pragma once

#include "custom_scene.hpp"

namespace gfxhpc::render_detail {

// Keep aggregate constants local so device code never needs a host address.
struct Palette {
    Vec3 teal{0.12f, 0.57f, 0.61f};
    Vec3 clay{0.86f, 0.25f, 0.11f};
    Vec3 gold{0.95f, 0.64f, 0.12f};
    Vec3 chalk{0.85f, 0.84f, 0.79f};
};

GFXHPC_RENDER_INLINE void open_scene(const Ray& ray, Hit& hit) {
    constexpr Palette colors{};
    intersect_sphere(ray, {-0.68f, 0.98f, -2.35f}, 0.98f, colors.teal, hit);
    intersect_sphere(ray, { 0.96f, 0.61f, -1.65f}, 0.61f, colors.clay, hit);
    intersect_sphere(ray, { 0.03f, 0.32f, -0.75f}, 0.32f, colors.gold, hit);
}

GFXHPC_RENDER_INLINE void cluster_scene(const Ray& ray, Hit& hit) {
    constexpr Palette colors{};
    // Stagger the rows to open gaps through the cluster.
    for (int row = 0; row < 5; ++row) {
        const float z = -0.35f - 1.4f * static_cast<float>(row);
        const float offset = (row % 2 == 0) ? -0.31f : 0.31f;

        for (int column = 0; column < 5; ++column) {
            const float x = 1.32f * static_cast<float>(column - 2) + offset;
            const int shape = (row * 3 + column * 2 + row * column) % 7;
            const float radius = 0.22f + 0.07f * static_cast<float>(shape);
            const Vec3 albedo = shape < 3 ? colors.gold : (shape < 5 ? colors.teal : colors.clay);
            intersect_sphere(ray, {x, radius, z}, radius, albedo, hit);
        }
    }
}

GFXHPC_RENDER_INLINE void intersect_wall(
    const Ray& ray,
    Vec3 inward,
    float distance_from_origin,
    Vec3 albedo,
    Hit& hit
) {
    const float slope = dot(ray.direction, inward);
    if (slope == 0.0f) {
        return;
    }

    const float distance = -(dot(ray.origin, inward) + distance_from_origin) / slope;
    if (distance <= 0.0f || distance >= hit.distance) {
        return;
    }

    const Vec3 point = ray.at(distance);
    if (point.y < 0.0f || point.y > 3.2f) {
        return;
    }

    const bool within_wall = inward.x == 0.0f
        ? fabsf(point.x) <= 2.0f
        : point.z >= -7.0f && point.z <= 4.5f;
    if (within_wall) {
        const Vec3 normal = slope < 0.0f ? inward : inward * -1.0f;
        hit = {distance, normal, albedo};
    }
}

GFXHPC_RENDER_INLINE void corridor_scene(const Ray& ray, Hit& hit) {
    constexpr Palette colors{};
    // Open roof and entrance. Colored side walls produce indirect color transfer.
    intersect_wall(ray, { 1.0f, 0.0f, 0.0f}, 2.0f, colors.clay, hit);
    intersect_wall(ray, {-1.0f, 0.0f, 0.0f}, 2.0f, colors.teal, hit);
    intersect_wall(ray, { 0.0f, 0.0f, 1.0f}, 7.0f, colors.chalk, hit);
    intersect_sphere(ray, {-0.92f, 0.84f, -0.85f}, 0.84f, colors.chalk, hit);
    intersect_sphere(ray, { 1.10f, 0.55f, -2.25f}, 0.55f, colors.gold, hit);
    intersect_sphere(ray, {-0.18f, 1.22f, -5.20f}, 1.22f, colors.chalk, hit);
}

GFXHPC_RENDER_INLINE Hit trace(
    const Ray& ray,
    int scene,
    float limit,
    const SceneView* custom = nullptr
) {
    if (custom) {
        return trace_custom(ray, *custom, limit);
    }

    Hit hit{limit, {}, {}};
    intersect_ground(ray, hit);

    switch (scene) {
        case 0:
            open_scene(ray, hit);
            break;
        case 1:
            cluster_scene(ray, hit);
            break;
        case 2:
            corridor_scene(ray, hit);
            break;
    }
    return hit;
}

}  // namespace gfxhpc::render_detail
