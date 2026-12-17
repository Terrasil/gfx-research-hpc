#pragma once

#include "sampling.hpp"

namespace gfxhpc::render_detail {

inline constexpr int custom_scene = 3;
inline constexpr int mesh_scene = 4;
inline constexpr int max_point_lights = 8;

struct PointLight {
    Vec3 position;
    Vec3 intensity;
};

struct Primitive {
    // A sphere stores its center in a. A triangle stores all three vertices.
    Vec3 a;
    Vec3 b;
    Vec3 c;
    float radius;
    Vec3 albedo;
    Vec3 emission;

    GFXHPC_RENDER_INLINE bool is_sphere() const {
        return radius > 0.0f;
    }
};

struct Bounds {
    Vec3 lower;
    Vec3 upper;
};

struct Node {
    Bounds bounds;
    int escape;  // First node after this entire subtree in depth-first order.
    int first;
    int count;   // Internal nodes have no primitives of their own.
};

// Both CPU and GPU kernels receive the same lightweight, read-only view.
// The backend binds the pointers to arrays in the target address space.
struct SceneView {
    Camera camera;
    Vec3 horizon;
    Vec3 zenith;
    bool ground;
    Vec3 ground_albedo;
    int node_count;
    const Node* nodes;
    const Primitive* objects;
    int light_count;
    PointLight lights[max_point_lights];
};

GFXHPC_RENDER_INLINE Camera pixel_camera(const Camera& corner, int x, int y) {
    Camera camera = corner;
    camera.pixel_corner = corner.pixel_corner
                        + corner.step_x * static_cast<float>(x)
                        + corner.step_y * static_cast<float>(y);
    return camera;
}

GFXHPC_RENDER_INLINE void intersect_triangle(
    const Ray& ray,
    const Primitive& triangle,
    Hit& closest
) {
    const Vec3 ab = triangle.b - triangle.a;
    const Vec3 ac = triangle.c - triangle.a;
    const Vec3 p = cross(ray.direction, ac);
    const float determinant = dot(ab, p);
    if (determinant == 0.0f) {
        return;
    }

    const Vec3 offset = ray.origin - triangle.a;
    const float u = dot(offset, p) / determinant;
    if (u < 0.0f || u > 1.0f) {
        return;
    }

    const Vec3 q = cross(offset, ab);
    const float v = dot(ray.direction, q) / determinant;
    if (v < 0.0f || u + v > 1.0f) {
        return;
    }

    const float distance = dot(ac, q) / determinant;
    if (distance > 0.0f && distance < closest.distance) {
        const Vec3 normal = normalize(cross(ab, ac));
        const Vec3 facing = determinant > 0.0f ? normal : normal * -1.0f;
        closest = {distance, facing, triangle.albedo, triangle.emission};
    }
}

GFXHPC_RENDER_INLINE bool clip_interval(
    float origin,
    float direction,
    float lower,
    float upper,
    float& entry,
    float& exit
) {
    if (direction == 0.0f) {
        return origin >= lower && origin <= upper;
    }

    const float first = (lower - origin) / direction;
    const float last = (upper - origin) / direction;
    entry = fmaxf(entry, fminf(first, last));
    exit = fminf(exit, fmaxf(first, last));
    return entry <= exit;
}

GFXHPC_RENDER_INLINE bool intersects(const Ray& ray, const Bounds& box, float limit) {
    float entry = 0.0f;
    const Vec3 o = ray.origin;
    const Vec3 d = ray.direction;
    return clip_interval(o.x, d.x, box.lower.x, box.upper.x, entry, limit)
        && clip_interval(o.y, d.y, box.lower.y, box.upper.y, entry, limit)
        && clip_interval(o.z, d.z, box.lower.z, box.upper.z, entry, limit);
}

GFXHPC_RENDER_INLINE void intersect_object(const Ray& ray, const Primitive& object, Hit& hit) {
    if (object.is_sphere()) {
        intersect_sphere(ray, object.a, object.radius, object.albedo, hit, object.emission);
    } else {
        intersect_triangle(ray, object, hit);
    }
}

template <bool any_hit = false>
GFXHPC_RENDER_INLINE Hit trace_custom(const Ray& ray, const SceneView& scene, float limit) {
    Hit hit{limit, {}, {}};
    if (scene.ground) {
        intersect_ground(ray, hit, scene.ground_albedo);
    }

    int index = 0;
    while (index < scene.node_count) {
        const Node& node = scene.nodes[index];
        if (!intersects(ray, node.bounds, hit.distance)) {
            index = node.escape;
            continue;
        }
        for (int i = 0; i < node.count; ++i) {
            intersect_object(ray, scene.objects[node.first + i], hit);
            if constexpr (any_hit) {
                if (hit.distance < limit) {
                    return hit;
                }
            }
        }
        ++index;
    }
    return hit;
}

}  // namespace gfxhpc::render_detail
