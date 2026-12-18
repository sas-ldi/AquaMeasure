#version 440

// Redressement de la video brute pendant la lecture : la meme geometrie que
// l'image d'arret (cv2.initUndistortRectifyMap), calculee par pixel. Source
// de rectify.frag.qsb : qsb --qt6 -o rectify.frag.qsb rectify.frag

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 frameSize;   // largeur, hauteur de la video, en pixels
    vec4 intrinsics;  // fx, fy, cx, cy de la camera
    vec4 distA;       // k1, k2, p1, p2
    vec4 distB;       // k3, k4, k5, k6
    vec4 row0;        // inverse de (P_affichage * R), ligne par ligne
    vec4 row1;
    vec4 row2;
    vec4 colR;        // couleurs du lecteur -> couleurs de l'image d'arret
    vec4 colG;
    vec4 colB;
};

layout(binding = 1) uniform sampler2D source;

void main()
{
    // Pixel d'affichage vise (centres de pixel aux entiers, comme OpenCV).
    vec3 p = vec3(qt_TexCoord0 * frameSize - vec2(0.5), 1.0);
    vec3 ray = vec3(dot(row0.xyz, p), dot(row1.xyz, p), dot(row2.xyz, p));
    vec4 black = vec4(0.0, 0.0, 0.0, 1.0) * qt_Opacity;
    if (ray.z <= 0.0) {
        fragColor = black;
        return;
    }
    vec2 n = ray.xy / ray.z;
    float r2 = dot(n, n);
    float r4 = r2 * r2;
    float r6 = r4 * r2;
    float radial = (1.0 + distA.x * r2 + distA.y * r4 + distB.x * r6)
                 / (1.0 + distB.y * r2 + distB.z * r4 + distB.w * r6);
    vec2 d = n * radial + vec2(
        2.0 * distA.z * n.x * n.y + distA.w * (r2 + 2.0 * n.x * n.x),
        distA.z * (r2 + 2.0 * n.y * n.y) + 2.0 * distA.w * n.x * n.y);
    vec2 raw = intrinsics.xy * d + intrinsics.zw;
    if (raw.x < 0.0 || raw.y < 0.0 || raw.x > frameSize.x - 1.0 || raw.y > frameSize.y - 1.0) {
        fragColor = black;
        return;
    }
    vec3 c = texture(source, (raw + vec2(0.5)) / frameSize).rgb;
    vec3 shown = clamp(vec3(dot(colR.xyz, c), dot(colG.xyz, c), dot(colB.xyz, c)), 0.0, 1.0);
    fragColor = vec4(shown, 1.0) * qt_Opacity;
}
