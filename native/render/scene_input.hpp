#pragma once

#include "bvh.hpp"

#include <cmath>
#include <cstdint>
#include <istream>
#include <stdexcept>
#include <type_traits>

namespace gfxhpc::render_detail {

inline bool finite_vector(Vec3 value) {
    return std::isfinite(value.x) && std::isfinite(value.y) && std::isfinite(value.z);
}

inline Vec3 read_vector(std::istream& input) {
    Vec3 value{};
    input >> value.x >> value.y >> value.z;
    if (!input || !finite_vector(value)) {
        throw std::runtime_error("Expected a finite scene vector");
    }
    return value;
}

inline Vec3 checked_color(Vec3 color, bool reflectance = false) {
    if (!finite_vector(color)) {
        throw std::runtime_error("Expected a finite color");
    }
    if (color.x < 0 || color.y < 0 || color.z < 0) {
        throw std::runtime_error("Negative scene color");
    }
    if (reflectance && (color.x > 1 || color.y > 1 || color.z > 1)) {
        throw std::runtime_error("Albedo exceeds one");
    }
    return color;
}

inline Vec3 read_color(std::istream& input, bool reflectance = false) {
    return checked_color(read_vector(input), reflectance);
}

inline void check_length(Vec3 v, const char* message) {
    const float squared = dot(v, v);
    if (!(squared > 0) || !std::isfinite(squared)) {
        throw std::runtime_error(message);
    }
}

inline Camera read_camera(std::istream& input, int width, int height) {
    const Vec3 eye = read_vector(input);
    const Vec3 target = read_vector(input);
    const Vec3 up = read_vector(input);
    float fov = 0;
    input >> fov;
    if (!input || !(fov > 0 && fov < 180)) {
        throw std::runtime_error("Invalid vertical field of view");
    }

    check_length(target - eye, "Invalid eye and target");
    const Vec3 forward = normalize(target - eye);
    const Vec3 horizontal = cross(target - eye, up);
    check_length(horizontal, "Camera up vector must not be parallel to view direction");
    const Vec3 right = normalize(horizontal);
    const Vec3 down = cross(forward, right);
    constexpr double half_radians_per_degree = 3.141592653589793 / 360.0;
    const auto step = static_cast<float>(2.0 * std::tan(fov * half_radians_per_degree) / height);
    const Vec3 step_x = right * step;
    const Vec3 step_y = down * step;
    const Vec3 corner = forward - step_x * (0.5f * width) - step_y * (0.5f * height);
    return {corner, step_x, step_y, eye};
}

inline Primitive read_object(std::istream& input, bool sphere) {
    Primitive object{};
    object.a = read_vector(input);
    if (sphere) {
        input >> object.radius;
        const float squared = object.radius * object.radius;
        if (!input || object.radius <= 0 || !(squared > 0) || !std::isfinite(squared)) {
            throw std::runtime_error("Invalid sphere radius");
        }
    } else {
        object.b = read_vector(input);
        object.c = read_vector(input);
        check_length(cross(object.b - object.a, object.c - object.a), "Invalid triangle");
    }
    object.albedo = read_color(input, true);
    object.emission = read_color(input);
    return object;
}

inline void read_view(std::istream& input, int width, int height, SceneView& scene) {
    scene.camera = read_camera(input, width, height);
    scene.horizon = read_color(input);
    scene.zenith = read_color(input);
}

inline void require_end(std::istream& input) {
    input >> std::ws;
    if (!input.eof()) {
        throw std::runtime_error("Unexpected trailing scene data");
    }
}

inline SceneView read_mesh_view(std::istream& input, int width, int height, SceneView cached) {
    if (cached.node_count <= 0) {
        throw std::runtime_error("Load a mesh before preparing scene 4");
    }
    read_view(input, width, height, cached);
    cached.light_count = 0;
    input >> std::ws;
    if (!input.eof()) {
        input >> cached.light_count;
        if (!input || cached.light_count < 0 || cached.light_count > max_point_lights) {
            throw std::runtime_error("Expected 0 to 8 point lights");
        }
        for (int i = 0; i < cached.light_count; ++i) {
            cached.lights[i].position = read_vector(input);
            cached.lights[i].intensity = read_color(input);
        }
        require_end(input);
    }
    return cached;
}

inline SceneView read_scene(std::istream& input, int width, int height, Geometry& storage) {
    SceneView scene{};
    read_view(input, width, height, scene);
    int ground = 0;
    input >> ground;
    if (!input || (ground != 0 && ground != 1)) {
        throw std::runtime_error("Invalid ground flag");
    }
    scene.ground = ground == 1;
    scene.ground_albedo = read_color(input, true);

    int spheres = 0;
    int triangles = 0;
    input >> spheres >> triangles;
    constexpr int max_count = 100000;
    if (!input || spheres < 0 || spheres > max_count || triangles < 0 || triangles > max_count) {
        throw std::runtime_error("Invalid primitive count");
    }
    storage.objects.clear();
    storage.objects.reserve(spheres + triangles);
    for (int i = 0; i < spheres + triangles; ++i) {
        storage.objects.push_back(read_object(input, i < spheres));
    }
    require_end(input);
    storage.build();
    storage.bind(scene);
    return scene;
}

// The mesh wire format contains only tightly packed little-endian float32s.
// Primitive also supports spheres. Its native memory layout is not a file format.
struct TriangleRecord {
    Vec3 a;
    Vec3 b;
    Vec3 c;
    Vec3 albedo;
    Vec3 emission;

    Primitive checked() const {
        if (!finite_vector(a) || !finite_vector(b) || !finite_vector(c)) {
            throw std::runtime_error("Non-finite mesh vertex");
        }
        check_length(cross(b - a, c - a), "Degenerate mesh triangle");
        return {a, b, c, 0, checked_color(albedo, true), checked_color(emission)};
    }
};

static_assert(sizeof(TriangleRecord) == 60 && std::is_trivially_copyable_v<TriangleRecord>);

inline int read_mesh_count(std::istream& header) {
    constexpr int max_count = 20000000;
    int count = 0;
    header >> count;
    if (!header || count < 1 || count > max_count) {
        throw std::runtime_error("Expected 1 to 20000000 mesh triangles");
    }
    require_end(header);
    return count;
}

inline Geometry read_mesh(std::istream& input, int count) {
    const std::uint16_t one = 1;
    if (*reinterpret_cast<const unsigned char*>(&one) != 1) {
        throw std::runtime_error("A little-endian host is required");
    }
    constexpr int block_size = 16384;
    std::vector<TriangleRecord> block(std::min(block_size, count));
    Geometry geometry;
    geometry.objects.reserve(count);
    while (count > 0) {
        const int length = std::min(count, block_size);
        input.read(reinterpret_cast<char*>(block.data()), length * sizeof(TriangleRecord));
        if (!input) {
            throw std::runtime_error("Truncated mesh data");
        }
        for (int i = 0; i < length; ++i) {
            geometry.objects.push_back(block[i].checked());
        }
        count -= length;
    }
    geometry.build();
    return geometry;
}

}  // namespace gfxhpc::render_detail
