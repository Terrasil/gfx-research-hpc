#pragma once

#include <cmath>

#if defined(__HIPCC__) || defined(__HIP__)
    #include <hip/hip_runtime.h>
    #define GFXHPC_RENDER_INLINE __host__ __device__ inline
#elif defined(__CUDACC__)
    #define GFXHPC_RENDER_INLINE __host__ __device__ inline
#else
    #define GFXHPC_RENDER_INLINE inline
#endif

namespace gfxhpc::render_detail {

struct Vec3 {
    float x;
    float y;
    float z;
};

GFXHPC_RENDER_INLINE Vec3 operator+(Vec3 a, Vec3 b) {
    return {a.x + b.x, a.y + b.y, a.z + b.z};
}

GFXHPC_RENDER_INLINE Vec3 operator-(Vec3 a, Vec3 b) {
    return {a.x - b.x, a.y - b.y, a.z - b.z};
}

GFXHPC_RENDER_INLINE Vec3 operator*(Vec3 a, float scale) {
    return {a.x * scale, a.y * scale, a.z * scale};
}

GFXHPC_RENDER_INLINE Vec3 operator*(Vec3 a, Vec3 b) {
    return {a.x * b.x, a.y * b.y, a.z * b.z};
}

GFXHPC_RENDER_INLINE float dot(Vec3 a, Vec3 b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

GFXHPC_RENDER_INLINE Vec3 cross(Vec3 a, Vec3 b) {
    return {
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x
    };
}

GFXHPC_RENDER_INLINE Vec3 normalize(Vec3 v) {
    return v * (1.0f / sqrtf(dot(v, v)));
}

struct Ray {
    Vec3 origin;
    Vec3 direction;

    GFXHPC_RENDER_INLINE Vec3 at(float distance) const {
        return origin + direction * distance;
    }
};

// All scenes use the same scale. Offset secondary rays along the geometric normal.
inline constexpr float surface_offset = 0.0001f;
inline constexpr float far_plane = 10000.0f;

struct Hit {
    float distance;
    Vec3 normal;
    Vec3 albedo;
    Vec3 emission{};
};

GFXHPC_RENDER_INLINE void intersect_sphere(
    const Ray& ray,
    Vec3 center,
    float radius,
    Vec3 albedo,
    Hit& closest,
    Vec3 emission = {}
) {
    const Vec3 to_center = center - ray.origin;
    const float projection = dot(to_center, ray.direction);
    const bool inside = dot(to_center, to_center) < radius * radius;
    if (!inside && projection <= 0.0f) {
        return;
    }

    // Work in local coordinates to avoid subtracting two large squared distances.
    const Vec3 perpendicular = to_center - ray.direction * projection;
    const float discriminant = radius * radius - dot(perpendicular, perpendicular);
    if (discriminant <= 0.0f) {
        return;
    }

    // A user camera can be inside an emissive sphere. Orient the normal inwards then.
    const float half_chord = sqrtf(discriminant);
    const float distance = inside ? projection + half_chord : projection - half_chord;
    if (distance > 0.0f && distance < closest.distance) {
        const Vec3 outward = normalize(ray.at(distance) - center);
        closest = {distance, inside ? outward * -1.0f : outward, albedo, emission};
    }
}

GFXHPC_RENDER_INLINE void intersect_ground(
    const Ray& ray,
    Hit& closest,
    Vec3 albedo = {0.76f, 0.75f, 0.71f}
) {
    if (ray.direction.y >= 0.0f) {
        return;
    }

    const float distance = -ray.origin.y / ray.direction.y;
    if (distance > 0.0f && distance < closest.distance) {
        closest = {distance, {0.0f, 1.0f, 0.0f}, albedo};
    }
}

}  // namespace gfxhpc::render_detail
