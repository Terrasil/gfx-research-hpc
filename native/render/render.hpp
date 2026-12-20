#pragma once

#include "sampling.hpp"
#include "scenes.hpp"

#include <cfloat>

namespace gfxhpc {

struct Pixel {
    float r;
    float g;
    float b;
};

struct Settings {
    int width;
    int height;
    int samples;
    int depth;
    int scene;
    int algorithm;
    unsigned seed;
    render_detail::SceneView custom{};
    int sample_offset = 0;
};

namespace render_detail {

GFXHPC_RENDER_INLINE Ray scatter(const Ray& ray, const Hit& hit, Sampler& rng) {
    const Vec3 point = ray.at(hit.distance) + hit.normal * surface_offset;
    return {point, sample_hemisphere(hit.normal, rng)};
}

GFXHPC_RENDER_INLINE Vec3 ambient_visibility(
    Ray ray,
    int scene,
    Sampler& rng,
    const SceneView* custom = nullptr
) {
    constexpr float radius = 2.5f;
    const Hit surface = trace(ray, scene, far_plane, custom);
    if (surface.distance == far_plane) {
        return {1.0f, 1.0f, 1.0f};
    }

    const Ray probe = scatter(ray, surface, rng);
    const bool clear = trace(probe, scene, radius, custom).distance == radius;
    const float visibility = clear ? 1.0f : 0.0f;
    return {visibility, visibility, visibility};
}

GFXHPC_RENDER_INLINE Vec3 sky(Vec3 direction, const SceneView* custom) {
    constexpr Vec3 horizon{1.00f, 0.95f, 0.85f};
    constexpr Vec3 zenith{0.49f, 0.70f, 0.98f};
    const float elevation = fmaxf(0.0f, fminf(1.0f, direction.y));
    if (custom) {
        return custom->horizon * (1.0f - elevation) + custom->zenith * elevation;
    }
    return horizon * (1.0f - elevation) + zenith * elevation;
}

// Incident point-light irradiance divided by pi. The path throughput already
// includes the current surface albedo. Point sources cannot be hit by scatter.
GFXHPC_RENDER_INLINE Vec3 point_lighting(Vec3 point, Vec3 normal, const SceneView& scene) {
    constexpr float inv_pi = 0.3183098861837907f;
    Vec3 sum{};
    for (int i = 0; i < scene.light_count; ++i) {
        const PointLight& light = scene.lights[i];
        const Vec3 delta = light.position - point;
        const float projection = dot(normal, delta);
        const float squared = dot(delta, delta);
        if (!(projection > 0 && squared > 0 && squared <= FLT_MAX)) {
            continue;
        }

        // Offset only the visibility test, keeping the radiometry at the hit.
        // Cap the offset for nearby lights and grazing angles.
        const float offset = fminf(surface_offset, 0.5f * projection);
        const Vec3 origin = point + normal * offset;
        const Vec3 segment = light.position - origin;
        const float length = sqrtf(dot(segment, segment));
        if (!(length > 0 && length <= FLT_MAX)) {
            continue;
        }
        const Ray shadow{origin, segment * (1.0f / length)};
        const float limit = length - fminf(surface_offset, length * 0.25f);
        if (trace_custom<true>(shadow, scene, limit).distance < limit) {
            continue;
        }
        const float cosine = projection / sqrtf(squared);
        sum = sum + light.intensity * (cosine * inv_pi / squared);
    }
    return sum;
}

GFXHPC_RENDER_INLINE Vec3 path_radiance(
    Ray ray,
    int scene,
    int depth,
    Sampler& rng,
    const SceneView* custom
) {
    Vec3 radiance{};
    Vec3 throughput{1.0f, 1.0f, 1.0f};

    for (int bounce = 0; ; ++bounce) {
        const Hit hit = trace(ray, scene, far_plane, custom);
        if (hit.distance == far_plane) {
            return radiance + throughput * sky(ray.direction, custom);
        }
        radiance = radiance + throughput * hit.emission;
        if (bounce == depth) {
            return radiance;
        }

        // Lambertian BRDF * cos(theta) / PDF simplifies to the diffuse albedo.
        throughput = throughput * hit.albedo;
        if (scene == mesh_scene && custom && custom->light_count > 0) {
            const Vec3 direct = point_lighting(ray.at(hit.distance), hit.normal, *custom);
            radiance = radiance + throughput * direct;
        }
        ray = scatter(ray, hit, rng);
    }
}

}  // namespace render_detail

// The caller validates Settings and supplies global image coordinates, even for
// partial images. There is no mutable state shared by pixels, tiles or devices.
GFXHPC_RENDER_INLINE Pixel render_pixel(const Settings& settings, int x, int y) {
    using namespace render_detail;
    const SceneView* custom = settings.scene >= custom_scene ? &settings.custom : nullptr;
    const Camera camera = custom
        ? pixel_camera(custom->camera, x, y)
        : make_camera(settings.width, settings.height, x, y);
    const auto key = pixel_key(settings.seed, x, y);
    Vec3 sum{};

    for (int sample = 0; sample < settings.samples; ++sample) {
        Sampler rng = sample_path(key, settings.sample_offset + sample);
        const Ray ray = camera.primary_ray(rng);
        const Vec3 value = settings.algorithm == 0
            ? ambient_visibility(ray, settings.scene, rng, custom)
            : path_radiance(ray, settings.scene, settings.depth, rng, custom);
        sum = sum + value;
    }

    const Vec3 mean = sum * (1.0f / static_cast<float>(settings.samples));
    return {mean.x, mean.y, mean.z};
}

}  // namespace gfxhpc

#undef GFXHPC_RENDER_INLINE
