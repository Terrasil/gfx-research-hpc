#include "render.hpp"
#include "scene_input.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <sstream>
#include <string>
#include <type_traits>

namespace {

using namespace gfxhpc;
using namespace gfxhpc::render_detail;

static_assert(sizeof(Pixel) == 3 * sizeof(float));
static_assert(std::is_trivially_copyable_v<Pixel>);
static_assert(std::is_trivially_copyable_v<Settings>);

void require(bool ok, const char* message) {
    if (!ok) {
        std::cerr << "Render test failed: " << message << '\n';
        std::exit(EXIT_FAILURE);
    }
}

bool near(float a, float b, float tolerance = 0.00001f) {
    return std::abs(a - b) <= tolerance;
}

void test_intersections() {
    const Ray forward{{0.0f, 0.5f, 2.0f}, {0.0f, 0.0f, -1.0f}};
    Hit hit{far_plane, {}, {}};
    intersect_sphere(forward, {0.0f, 0.5f, -2.0f}, 0.5f, {}, hit);
    require(near(hit.distance, 3.5f), "sphere distance");
    require(near(hit.normal.z, 1.0f), "sphere normal");
    intersect_sphere(forward, {0.0f, 0.5f, -5.0f}, 1.0f, {}, hit);
    require(near(hit.distance, 3.5f), "farther sphere must not replace nearest");

    const Ray down{{0.0f, 1.0f, 3.0f}, {0.0f, -1.0f, 0.0f}};
    require(near(trace(down, 0, far_plane).distance, 1.0f), "ground distance");
    require(near(trace(down, 0, 0.5f).distance, 0.5f), "visibility radius");

    const Ray side{{0.0f, 1.0f, 3.0f}, {1.0f, 0.0f, 0.0f}};
    require(near(trace(side, 2, far_plane).distance, 2.0f), "corridor wall");
    require(near(trace(side, 1, far_plane).distance, far_plane), "open boundary");
}

void test_custom_geometry() {
    Geometry geometry;
    std::istringstream input(
        "4 2 0  0 2 0  0 1 0  90 "              // View along -X.
        "0 0 0  0 0 0  0 0 0 0  1 1 "
        "-3 2 0  1  0 0 0  1 2 3 "               // Sphere behind the triangle.
        "0 -9 -12  0 -9 12  0 19 0  0 0 0  4 2 1"
    );
    Settings settings{3, 3, 8, 2, custom_scene, 1, 123};
    settings.custom = read_scene(input, settings.width, settings.height, geometry);
    const SceneView& scene = settings.custom;
    const Camera center = pixel_camera(scene.camera, 1, 1);
    require(center.eye.x == 4 && center.eye.y == 2, "custom eye");
    require(near(center.step_x.z, -2.0f / 3.0f), "camera horizontal orientation");
    require(near(center.step_y.y, -2.0f / 3.0f), "camera vertical FOV");
    const Pixel pixel = render_pixel(settings, 1, 1);
    require(pixel.r == 4 && pixel.g == 2 && pixel.b == 1, "HDR emission");

    const Ray reverse{{-1, 2, 0}, {1, 0, 0}};
    const Hit back = trace_custom(reverse, scene, far_plane);
    require(near(back.distance, 1) && back.normal.x < 0 && back.emission.x == 4,
            "triangle back face");
    require(near(trace_custom(reverse, scene, 0.5f).distance, 0.5f), "AO radius limit");
    const Ray inside{{-3, 2, 0}, {0, 1, 0}};
    const Hit sphere = trace_custom(inside, scene, far_plane);
    require(near(sphere.distance, 1) && sphere.normal.y < 0 && sphere.emission.z == 3,
            "interior of a sphere");
    settings.algorithm = 0;
    const Pixel ao = render_pixel(settings, 1, 1);
    require(ao.r == 1 && ao.g == 1 && ao.b == 1, "AO ignores surface emission");
}

void test_custom_environment() {
    std::istringstream input("0 1 0  0 1 -1  0 1 0  45  2 2 2  4 4 4  0 0.5 1 0  0 0");
    Geometry geometry;
    SceneView scene = read_scene(input, 1, 1, geometry);
    const Ray down{{0, 1, 0}, {0, -1, 0}};
    require(near(trace_custom(down, scene, far_plane).distance, far_plane), "no ground");
    require(near(sky(down.direction, &scene).x, 2.0f), "sky below horizon");
    require(near(sky({0, 1, 0}, &scene).x, 4.0f), "sky at zenith");
    scene.ground = true;
    const Hit ground = trace_custom(down, scene, far_plane);
    require(near(ground.distance, 1) && near(ground.albedo.x, 0.5f), "custom ground");
    scene.zenith = scene.horizon;
    Sampler rng{841};
    const Vec3 reflected = path_radiance(down, custom_scene, 1, rng, &scene);
    require(near(reflected.x, 1) && near(reflected.y, 2) && near(reflected.z, 0),
            "Lambertian material under uniform sky");
}

void test_bvh() {
    Geometry geometry;
    for (int i = -10; i <= 10; ++i) {
        const float x = 0.5f * i;
        Primitive sphere{};
        sphere.a = {x, 0.0f, -2.0f};
        sphere.radius = 0.22f;
        geometry.objects.push_back(sphere);
        Primitive triangle{};
        triangle.a = {x, -1, -3};
        triangle.b = {x + 0.4f, -1, -3};
        triangle.c = {x, 1, -3};
        geometry.objects.push_back(triangle);
    }
    geometry.build();
    SceneView scene{};
    scene.objects = geometry.objects.data();
    scene.nodes = geometry.nodes.data();
    scene.node_count = static_cast<int>(geometry.nodes.size());
    require(scene.node_count > 1 && scene.nodes[0].escape == scene.node_count, "BVH root");

    Sampler rng{324};
    int hits = 0;
    for (int i = 0; i < 2048; ++i) {
        const Vec3 origin{rng.next() * 12 - 6, rng.next() * 2 - 1, 0};
        const Vec3 direction = i % 2 == 0 ? Vec3{0, 0, -1} : normalize({rng.next() - 0.5f, 0, -1});
        const Ray ray{origin, direction};
        const float limit = i % 3 == 0 ? 2.5f : far_plane;
        Hit brute{limit, {}, {}};
        for (const Primitive& object : geometry.objects) {
            intersect_object(ray, object, brute);
        }
        const Hit accelerated = trace_custom(ray, scene, limit);
        require(accelerated.distance == brute.distance, "BVH agrees with exhaustive trace");
        hits += brute.distance < limit;
    }
    require(hits > 0 && hits < 2048, "coverage of hits and misses");
}

template <class Operation>
bool rejects(Operation operation) {
    try {
        operation();
    } catch (const std::runtime_error&) {
        return true;
    }
    return false;
}

constexpr TriangleRecord panel{
    {-5, -5, -1}, {5, -5, -1}, {0, 5, -1}, {0, 0, 0}, {3, 2, 1}
};
constexpr auto view_text = "0 0 0  0 0 -1  0 1 0  60  1 1 1  1 1 1";

std::string packed(const TriangleRecord& record) {
    return {reinterpret_cast<const char*>(&record), sizeof(record)};
}

void test_mesh_stream() {
    // Cross a binary block boundary, including coincident triangle centroids.
    constexpr int count = 16385;
    std::string data;
    const auto record = packed(panel);
    data.reserve(record.size() * count);
    for (int i = 0; i < count; ++i) {
        data += record;
    }
    std::istringstream input(data + "prepare\n");
    const Geometry geometry = read_mesh(input, count);
    require(geometry.objects.size() == count, "all records read");
    require(geometry.nodes.size() <= count, "bounded node storage");
    std::string command;
    std::getline(input, command);
    require(command == "prepare", "mesh reader did not consume next command");

    SceneView cached{};
    geometry.bind(cached);
    std::istringstream first(view_text);
    Settings settings{1, 1, 2, 2, mesh_scene, 1, 460};
    settings.custom = read_mesh_view(first, 1, 1, cached);
    const Pixel light = render_pixel(settings, 0, 0);
    require(light.r == 3 && light.g == 2 && light.b == 1, "mesh emission");

    std::istringstream second("0 0 0  0 0 1  0 1 0  30  2 4 6  2 4 6");
    settings.custom = read_mesh_view(second, 1, 1, cached);
    require(settings.custom.nodes == cached.nodes && settings.custom.objects == cached.objects,
            "camera updates leave geometry resident");
    const Pixel sky_color = render_pixel(settings, 0, 0);
    require(sky_color.r == 2 && sky_color.g == 4 && sky_color.b == 6, "camera update");
}

void test_point_lights() {
    Geometry geometry;
    Primitive surface = panel.checked();
    surface.albedo = {0.5f, 0.25f, 0.75f};
    surface.emission = {0, 0, 0.125f};
    geometry.objects.push_back(surface);
    geometry.build();
    SceneView cached{};
    geometry.bind(cached);
    const auto read = [&](const std::string& lights) {
        std::istringstream input("0 0 0  0 0 -1  0 1 0  60  0 0 0  0 0 0 " + lights);
        return read_mesh_view(input, 1, 1, cached);
    };

    const Ray ray{{0, 0, 0}, {0, 0, -1}};
    const auto shade = [&](const SceneView& scene, int depth) {
        Sampler rng{419};
        return path_radiance(ray, mesh_scene, depth, rng, &scene);
    };
    constexpr float pi = 3.141592653589793f;
    const auto view = read(
        "4  0 0 1  8 0 0 "    // Normal incidence at distance 2.
        "3 0 3  0 5 0 "       // Cosine 4/5 at distance 5.
        "0 0 -2  0 0 10 "     // Behind the receiver.
        "0 0 -1  1 1 1"       // Coincident with the receiver.
    );
    require(view.light_count == 4, "point light count");
    const auto color = shade(view, 1);
    require(near(color.x, 1.0f / pi) && near(color.y, 0.04f / pi) && near(color.z, 0.125f),
            "cosine, inverse square, albedo and surface emission");
    require(shade(view, 0).x == 0, "no direct lighting beyond the bounce limit");
    require(shade(read(""), 1).x == 0 && shade(read("0"), 1).x == 0, "optional light list");

    // The blocker is behind the camera and can only affect the shadow rays.
    Primitive blocker = surface;
    blocker.emission = {};
    blocker.a.z = blocker.b.z = blocker.c.z = 0.5f;
    geometry.objects.push_back(blocker);
    geometry.build();
    geometry.bind(cached);
    const auto occluded = shade(read("1  0 0 1  8 0 0"), 1);
    require(occluded.x == 0, "shadow ray blocked between hit and light");
    const auto clear = shade(read("1  0 0 0  2 0 0"), 1);
    require(near(clear.x, 1.0f / pi), "blocker beyond light ignored");
    for (auto invalid : {"-1", "9", "1 0 0 0 0 1", "1 0 0 0 -1 1 1", "0 0", "bad"}) {
        require(rejects([&] { read(invalid); }), "invalid point light list");
    }
}

void test_indirect_point_light() {
    Geometry geometry;
    Primitive front = panel.checked();
    front.albedo = {0.5f, 0.5f, 0.5f};
    front.emission = {};
    Primitive back = front;
    back.a.z = back.b.z = back.c.z = 1;
    geometry.objects = {front, back};
    geometry.build();

    SceneView scene{};
    geometry.bind(scene);
    scene.light_count = 1;
    scene.lights[0] = {{0, 0, 0}, {1, 1, 1}};
    const Ray ray{{0, 0, 0}, {0, 0, -1}};
    Sampler probe{419};
    const Hit first = trace_custom(ray, scene, far_plane);
    const Ray reflected = scatter(ray, first, probe);
    const Hit second = trace_custom(reflected, scene, far_plane);
    require(second.distance < far_plane, "second diffuse surface reached");

    const Vec3 point = reflected.at(second.distance);
    const float squared = dot(point, point);
    const float cosine = 1.0f / std::sqrt(squared);
    constexpr float pi = 3.141592653589793f;
    const float expected = (0.5f + 0.25f * cosine / squared) / pi;
    Sampler rng{419};
    const auto result = path_radiance(ray, mesh_scene, 2, rng, &scene);
    require(near(result.x, expected), "point light through two diffuse bounces");
}

void test_invalid_mesh() {
    for (auto header : {"", "-1", "0", "20000001", "100 unknown"}) {
        std::istringstream input(header);
        require(rejects([&] { read_mesh_count(input); }), "invalid mesh count");
    }
    std::istringstream header("20000000");
    require(read_mesh_count(header) == 20000000, "maximum mesh count");

    std::istringstream input(packed(panel));
    require(rejects([&] { read_mesh(input, 2); }), "truncated binary mesh");
    std::istringstream camera(view_text);
    require(rejects([&] { read_mesh_view(camera, 1, 1, {}); }), "missing mesh");
    const auto invalid = [](const TriangleRecord& record) {
        std::istringstream bytes(packed(record));
        return rejects([&] { read_mesh(bytes, 1); });
    };
    auto record = panel;
    record.a.x = std::numeric_limits<float>::quiet_NaN();
    require(invalid(record), "nonfinite vertex");
    record = panel;
    record.b = record.c;
    require(invalid(record), "zero-area triangle");
    record = panel;
    record.albedo.z = 1.01f;
    require(invalid(record), "invalid albedo");
    record = panel;
    record.emission.y = std::numeric_limits<float>::infinity();
    require(invalid(record), "nonfinite emission");
}

void test_invalid_scene() {
    constexpr auto valid = "0 0 0  0 0 -1  0 1 0  45  1 1 1  1 1 1  0 0 0 0 ";
    const auto rejected = [](const std::string& data) {
        std::istringstream input(data);
        Geometry storage;
        try {
            read_scene(input, 8, 6, storage);
        } catch (const std::runtime_error&) {
            return true;
        }
        return false;
    };
    require(rejected("0 0 0  0 0 0  0 1 0  60"), "empty view vector");
    require(rejected("0 0 0  1 2 3  1 2 3  60"), "up parallel to direction");
    require(rejected(std::string(valid) + "100001 0"), "object count limit");
    require(rejected(std::string(valid) + "0 0 unknown"), "unexpected tokens");
    require(rejected(std::string(valid) + "1 0 0 0 0 -1 1 1 1 0 0 0"), "negative radius");
    require(rejected(std::string(valid) + "1 0 0 0 0 1 1 1 1"), "truncated sphere");
    require(rejected(std::string(valid) + "0 1 0 0 0 1 0 0 2 0 0 1 1 1 0 0 0"),
            "collinear vertices");
}

void test_cosine_sampling() {
    constexpr int draws = 32768;
    Sampler rng{7465};
    const Vec3 normal = normalize({0.7f, -0.5f, 0.4f});
    double sum = 0.0;

    for (int i = 0; i < draws; ++i) {
        const Vec3 direction = sample_hemisphere(normal, rng);
        require(near(dot(direction, direction), 1.0f), "unit hemisphere direction");
        const float cosine = dot(normal, direction);
        require(cosine >= -0.00001f, "direction below hemisphere");
        sum += cosine;
    }

    // Integral of 2 cos^2(theta) sin(theta) over a hemisphere.
    require(std::abs(sum / draws - 2.0 / 3.0) < 0.01, "cosine distribution");
}

void test_prefix() {
    Settings settings{32, 24, 16, 1, 2, 0, 917};
    const auto key = pixel_key(settings.seed, 10, 15);
    const Camera camera = make_camera(settings.width, settings.height, 10, 15);
    float sum = 0.0f;

    for (int sample = 0; sample < 64; ++sample) {
        Sampler rng = sample_path(key, sample);
        const Ray ray = camera.primary_ray(rng);
        sum += ambient_visibility(ray, settings.scene, rng).x;
        settings.samples = sample + 1;
        const Pixel pixel = render_pixel(settings, 10, 15);
        require(near(pixel.r, sum / static_cast<float>(settings.samples)), "sample prefix");
    }

    const Pixel first = render_pixel(settings, 10, 15);
    settings.depth = 8;
    const Pixel second = render_pixel(settings, 10, 15);
    require(first.r == second.r, "AO must ignore path depth");
}

void test_images() {
    for (int scene = 0; scene < 3; ++scene) {
        for (int algorithm = 0; algorithm < 2; ++algorithm) {
            Settings settings{17, 13, 16, 4, scene, algorithm, 37};
            bool seed_changes_pixels = false;
            bool extra_bounces_return_light = false;
            for (int y = 0; y < settings.height; ++y) {
                for (int x = 0; x < settings.width; ++x) {
                    const Pixel p = render_pixel(settings, x, y);
                    const Pixel same = render_pixel(settings, x, y);
                    require(p.r == same.r && p.g == same.g && p.b == same.b, "repeatability");
                    for (float channel : {p.r, p.g, p.b}) {
                        require(channel >= 0.0f && channel <= 1.00001f, "linear color range");
                    }

                    auto other = settings;
                    other.seed += 1;
                    const Pixel changed = render_pixel(other, x, y);
                    seed_changes_pixels |= changed.r != p.r;

                    if (algorithm == 0) {
                        require(p.r == p.g && p.g == p.b, "monochrome AO");
                    } else {
                        auto shorter = settings;
                        shorter.depth = 1;
                        const Pixel direct = render_pixel(shorter, x, y);
                        require(direct.r <= p.r && direct.g <= p.g && direct.b <= p.b,
                                "shared path prefix and nonnegative indirect light");
                        extra_bounces_return_light |= direct.r < p.r;
                    }
                }
            }
            require(seed_changes_pixels, "seed must affect the result");
            require(algorithm == 0 || extra_bounces_return_light, "indirect lighting");
        }
    }
}

}  // namespace

int main() {
    test_intersections();
    test_custom_geometry();
    test_custom_environment();
    test_bvh();
    test_mesh_stream();
    test_point_lights();
    test_indirect_point_light();
    test_invalid_mesh();
    test_invalid_scene();
    test_cosine_sampling();
    test_prefix();
    test_images();
    std::cout << "Render tests passed\n";
}
