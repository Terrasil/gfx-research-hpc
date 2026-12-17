#pragma once

#include "geometry.hpp"

#include <cstdint>

namespace gfxhpc::render_detail {

// The PCG RXS-M-XS output permutation and its 32-bit LCG step.
GFXHPC_RENDER_INLINE std::uint32_t mix(std::uint32_t key) {
    const std::uint32_t state = key * 747796405u + 2891336453u;
    const unsigned shift = (state >> 28u) + 4u;
    const std::uint32_t word = ((state >> shift) ^ state) * 277803737u;
    return (word >> 22u) ^ word;
}

GFXHPC_RENDER_INLINE std::uint32_t pixel_key(unsigned seed, int x, int y) {
    const auto column = static_cast<std::uint32_t>(x);
    const auto row = static_cast<std::uint32_t>(y);
    return mix(mix(mix(seed) + row) ^ column);
}

struct Sampler {
    std::uint32_t counter;

    GFXHPC_RENDER_INLINE float next() {
        // Exactly 24 bits convert to float without rounding to one.
        return static_cast<float>(mix(counter++) >> 8u) * 0x1p-24f;
    }
};

// Indexing each path separately keeps the camera samples independent of recursion
// depth, early exits, and the number of samples requested by another run.
GFXHPC_RENDER_INLINE Sampler sample_path(std::uint32_t pixel, int sample) {
    return {mix(pixel + static_cast<std::uint32_t>(sample))};
}

GFXHPC_RENDER_INLINE Vec3 sample_hemisphere(Vec3 normal, Sampler& rng) {
    constexpr float two_pi = 6.28318530718f;
    const float u = rng.next();
    const float phi = rng.next() * two_pi;
    const float radius = sqrtf(u);

    const Vec3 axis = fabsf(normal.y) > 0.9f
        ? Vec3{1.0f, 0.0f, 0.0f}
        : Vec3{0.0f, 1.0f, 0.0f};
    const Vec3 tangent = normalize(cross(axis, normal));
    const Vec3 bitangent = cross(normal, tangent);

    // Project a uniform disk onto the hemisphere. PDF = cos(theta) / pi.
    return tangent * (radius * cosf(phi))
         + bitangent * (radius * sinf(phi))
         + normal * sqrtf(1.0f - u);
}

struct Camera {
    Vec3 pixel_corner;
    Vec3 step_x;
    Vec3 step_y;
    Vec3 eye{0.0f, 1.65f, 4.5f};

    GFXHPC_RENDER_INLINE Ray primary_ray(Sampler& rng) const {
        // Sequence the calls explicitly. Function argument order is unspecified.
        const float u = rng.next();
        const float v = rng.next();
        const Vec3 view = pixel_corner + step_x * u + step_y * v;
        return {eye, normalize(view)};
    }
};

GFXHPC_RENDER_INLINE Camera make_camera(int width, int height, int x, int y) {
    const Vec3 forward = normalize({0.0f, -0.16f, -1.0f});
    const Vec3 right{1.0f, 0.0f, 0.0f};
    const Vec3 down = cross(forward, right);
    constexpr float half_height = 0.41421356f;  // 45 degree vertical FOV
    const float step = 2.0f * half_height / static_cast<float>(height);
    const Vec3 step_x = right * step;
    const Vec3 step_y = down * step;
    const float dx = static_cast<float>(x) - 0.5f * static_cast<float>(width);
    const float dy = static_cast<float>(y) - 0.5f * static_cast<float>(height);
    return {forward + step_x * dx + step_y * dy, step_x, step_y};
}

}  // namespace gfxhpc::render_detail
