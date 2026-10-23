import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';

export default function PlasmaOrbBlue({ intensity = 1.0 }) {
  const containerRef = useRef(null);
  const intensityRef = useRef(intensity);

  useEffect(() => {
    intensityRef.current = intensity;
  }, [intensity]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let animId = null;
    let isTabVisible = !document.hidden;

    // 1. Scene, Camera & Renderer
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, container.clientWidth / container.clientHeight, 0.1, 100);
    camera.position.set(0, 0, 7.5);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setClearColor(0x040814, 1.0);
    container.appendChild(renderer.domElement);

    // 2. Post-Processing Bloom Pass
    const composer = new EffectComposer(renderer);
    const renderPass = new RenderPass(scene, camera);
    composer.addPass(renderPass);

    const bloomPass = new UnrealBloomPass(
      new THREE.Vector2(Math.floor(container.clientWidth * 0.5), Math.floor(container.clientHeight * 0.5)),
      1.4, // Strength
      0.9, // Radius
      0.15 // Threshold
    );
    composer.addPass(bloomPass);

    // 3. FBM Simplex Noise Plasma Shader (Optimized ALU instructions & precision)
    const vertexShader = `
      precision highp float;
      varying vec3 vNormal;
      varying vec3 vPosition;
      varying vec3 vWorldPosition;
      
      void main() {
        vNormal = normalize(normalMatrix * normal);
        vPosition = position;
        vec4 worldPos = modelMatrix * vec4(position, 1.0);
        vWorldPosition = worldPos.xyz;
        gl_Position = projectionMatrix * viewMatrix * worldPos;
      }
    `;

    const fragmentShader = `
      precision highp float;
      varying vec3 vNormal;
      varying vec3 vPosition;
      varying vec3 vWorldPosition;
      
      uniform float uTime;
      uniform float uIntensity;

      // Simplex 3D Noise Utilities (Optimized)
      vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
      vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
      vec4 permute(vec4 x) { return mod289(((x*34.0)+1.0)*x); }
      vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

      float snoise(vec3 v) {
        const vec2 C = vec2(1.0/6.0, 1.0/3.0);
        const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
        vec3 i  = floor(v + dot(v, C.yyy));
        vec3 x0 = v - i + dot(i, C.xxx);
        vec3 g = step(x0.yzx, x0.xyz);
        vec3 l = 1.0 - g;
        vec3 i1 = min( g.xyz, l.zxy );
        vec3 i2 = max( g.xyz, l.zxy );
        vec3 x1 = x0 - i1 + C.xxx;
        vec3 x2 = x0 - i2 + C.yyy;
        vec3 x3 = x0 - D.yyy;
        i = mod289(i);
        vec4 p = permute( permute( permute(
                  i.z + vec4(0.0, i1.z, i2.z, 1.0 ))
                + i.y + vec4(0.0, i1.y, i2.y, 1.0 ))
                + i.x + vec4(0.0, i1.x, i2.x, 1.0 ));
        vec3  ns = 0.142857142857 * D.wyz - D.xzx;
        vec4 j = p - 49.0 * floor(p * ns.z);
        vec4 x_ = floor(j * ns.z);
        vec4 y_ = floor(j - 7.0 * x_ );
        vec4 x = x_ *ns.x + ns.yyyy;
        vec4 y = y_ *ns.x + ns.yyyy;
        vec4 h = 1.0 - abs(x) - abs(y);
        vec4 b0 = vec4( x.xy, y.xy );
        vec4 b1 = vec4( x.zw, y.zw );
        vec4 s0 = floor(b0)*2.0 + 1.0;
        vec4 s1 = floor(b1)*2.0 + 1.0;
        vec4 sh = -step(h, vec4(0.0));
        vec4 a0 = b0.xzyw + s0.xzyw*sh.xxyy ;
        vec4 a1 = b1.xzyw + s1.xzyw*sh.zzww ;
        vec3 p0 = vec3(a0.xy,h.x);
        vec3 p1 = vec3(a0.zw,h.y);
        vec3 p2 = vec3(a1.xy,h.z);
        vec3 p3 = vec3(a1.zw,h.w);
        vec4 norm = taylorInvSqrt(vec4(dot(p0,p0), dot(p1,p1), dot(p2, p2), dot(p3,p3)));
        p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
        vec4 m = max(0.6 - vec4(dot(x0,x0), dot(x1,x1), dot(x2,x2), dot(x3,x3)), 0.0);
        m = m * m;
        return 42.0 * dot( m*m, vec4( dot(p0,x0), dot(p1,x1), dot(p2,x2), dot(p3,x3) ) );
      }

      // Optimized FBM (4 octaves retains full turbulence and saves 20% fragment load)
      float fbm(vec3 p) {
        float value = 0.0;
        float amplitude = 0.5;
        float frequency = 1.0;
        for (int i = 0; i < 4; i++) {
          value += amplitude * snoise(p * frequency);
          frequency *= 2.0;
          amplitude *= 0.5;
        }
        return value;
      }

      void main() {
        vec3 viewDir = normalize(cameraPosition - vWorldPosition);
        float fresnel = pow(1.0 - max(dot(viewDir, vNormal), 0.0), 3.0);

        // Turbulent FBM offset by time
        vec3 noiseCoord = vPosition * 1.6 + vec3(0.0, 0.0, uTime * 0.45);
        float n = fbm(noiseCoord) * 0.5 + 0.5;

        // Color Ramp: #0a2e73 (Navy) -> #33baff (Cyan) -> #e8faff (White-Core)
        const vec3 navyBlue = vec3(0.039, 0.18, 0.451);
        const vec3 cyanBlue = vec3(0.2, 0.729, 1.0);
        const vec3 whiteCore = vec3(0.91, 0.98, 1.0);

        vec3 plasmaColor = mix(navyBlue, cyanBlue, smoothstep(0.15, 0.65, n));
        plasmaColor = mix(plasmaColor, whiteCore, smoothstep(0.65, 0.95, n));

        // Add Fresnel Rim Glow
        vec3 rimGlow = vec3(0.2, 0.75, 1.0) * (fresnel * 2.2);
        vec3 finalColor = (plasmaColor + rimGlow) * uIntensity;

        gl_FragColor = vec4(finalColor, 0.92);
      }
    `;

    const plasmaUniforms = {
      uTime: { value: 0 },
      uIntensity: { value: intensityRef.current }
    };

    // Detail level 16 gives completely smooth sphere with 75% fewer vertices than 32
    const orbGeo = new THREE.IcosahedronGeometry(1.4, 16);
    const orbMat = new THREE.ShaderMaterial({
      vertexShader,
      fragmentShader,
      uniforms: plasmaUniforms,
      transparent: true,
      blending: THREE.AdditiveBlending
    });
    const orbMesh = new THREE.Mesh(orbGeo, orbMat);
    scene.add(orbMesh);

    // 4. Central 4-Point Star Lens Flare Sprite
    const canvas = document.createElement('canvas');
    canvas.width = 128;
    canvas.height = 128;
    const ctx = canvas.getContext('2d');
    const grad = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
    grad.addColorStop(0, 'rgba(255, 255, 255, 1.0)');
    grad.addColorStop(0.3, 'rgba(159, 217, 255, 0.8)');
    grad.addColorStop(0.7, 'rgba(51, 186, 255, 0.2)');
    grad.addColorStop(1, 'rgba(10, 46, 115, 0.0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 128);

    // 4-Point Star Core
    ctx.fillStyle = 'rgba(255, 255, 255, 0.9)';
    ctx.beginPath();
    ctx.moveTo(64, 10); ctx.lineTo(68, 60); ctx.lineTo(118, 64); ctx.lineTo(68, 68);
    ctx.lineTo(64, 118); ctx.lineTo(60, 68); ctx.lineTo(10, 64); ctx.lineTo(60, 60);
    ctx.closePath();
    ctx.fill();

    const flareTexture = new THREE.CanvasTexture(canvas);
    const flareMat = new THREE.SpriteMaterial({
      map: flareTexture,
      transparent: true,
      blending: THREE.AdditiveBlending
    });
    const flareSprite = new THREE.Sprite(flareMat);
    flareSprite.scale.set(3.2, 3.2, 1.0);
    scene.add(flareSprite);

    // 5. ~250 Ember/Spark Particles (#9fd9ff) Drifting in Spherical Shell
    const numSparks = 250;
    const sparkPositions = new Float32Array(numSparks * 3);
    // Packed typed array: [baseR, speedTheta, speedPhi, phase] per spark to eliminate object lookups
    const sparkData = new Float32Array(numSparks * 4);

    for (let i = 0; i < numSparks; i++) {
      const u = Math.random();
      const v = Math.random();
      const theta = u * 2.0 * Math.PI;
      const phi = Math.acos(2.0 * v - 1.0);
      const r = 1.5 + Math.random() * 0.7;

      sparkPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      sparkPositions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
      sparkPositions[i * 3 + 2] = r * Math.cos(phi);

      const dIdx = i * 4;
      sparkData[dIdx] = r; // baseR
      sparkData[dIdx + 1] = (Math.random() * 0.015 + 0.005) * (Math.random() > 0.5 ? 1 : -1); // speedTheta
      sparkData[dIdx + 2] = (Math.random() * 0.01 + 0.003) * (Math.random() > 0.5 ? 1 : -1); // speedPhi
      sparkData[dIdx + 3] = Math.random() * Math.PI * 2; // phase
    }

    const sparkGeo = new THREE.BufferGeometry();
    sparkGeo.setAttribute('position', new THREE.BufferAttribute(sparkPositions, 3));
    const sparkMat = new THREE.PointsMaterial({
      color: 0x9fd9ff,
      size: 0.05,
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending
    });
    const sparkSystem = new THREE.Points(sparkGeo, sparkMat);
    scene.add(sparkSystem);

    // 6. Dark Starfield Background (2 Layers: White Stars & Pale-Blue Stars)
    // Layer 1: White Stars
    const numWhiteStars = 300;
    const whiteStarPos = new Float32Array(numWhiteStars * 3);
    for (let i = 0; i < numWhiteStars; i++) {
      whiteStarPos[i * 3] = (Math.random() - 0.5) * 50;
      whiteStarPos[i * 3 + 1] = (Math.random() - 0.5) * 35;
      whiteStarPos[i * 3 + 2] = -25 + Math.random() * 35;
    }
    const whiteStarGeo = new THREE.BufferGeometry();
    whiteStarGeo.setAttribute('position', new THREE.BufferAttribute(whiteStarPos, 3));
    const whiteStarMat = new THREE.PointsMaterial({ color: 0xffffff, size: 0.035, transparent: true, opacity: 0.7 });
    const whiteStarSystem = new THREE.Points(whiteStarGeo, whiteStarMat);
    scene.add(whiteStarSystem);

    // Layer 2: Pale-Blue Stars
    const numBlueStars = 300;
    const blueStarPos = new Float32Array(numBlueStars * 3);
    for (let i = 0; i < numBlueStars; i++) {
      blueStarPos[i * 3] = (Math.random() - 0.5) * 50;
      blueStarPos[i * 3 + 1] = (Math.random() - 0.5) * 35;
      blueStarPos[i * 3 + 2] = -25 + Math.random() * 35;
    }
    const blueStarGeo = new THREE.BufferGeometry();
    blueStarGeo.setAttribute('position', new THREE.BufferAttribute(blueStarPos, 3));
    const blueStarMat = new THREE.PointsMaterial({ color: 0x9fd9ff, size: 0.045, transparent: true, opacity: 0.6 });
    const blueStarSystem = new THREE.Points(blueStarGeo, blueStarMat);
    scene.add(blueStarSystem);

    // 7. Animation Loop with cancellation handle & visibility pausing
    const clock = new THREE.Clock();

    const animate = () => {
      animId = requestAnimationFrame(animate);

      if (!isTabVisible) return;

      const dt = clock.getDelta();
      const time = clock.getElapsedTime();

      const curIntensity = Math.min(Math.max(intensityRef.current, 0.4), 2.5);

      // Update Uniforms & Bloom Strength
      plasmaUniforms.uTime.value = time;
      plasmaUniforms.uIntensity.value = curIntensity;
      bloomPass.strength = 1.4 * curIntensity;

      // Idle Rotation (~0.06 rad/s on Y)
      orbMesh.rotation.y += 0.06 * dt;

      // Flare Sprite Rotation & Audio Pulse
      flareSprite.material.rotation += 0.2 * dt;
      const pulseScale = 3.2 * (1.0 + Math.sin(time * 3.0) * 0.08) * curIntensity;
      flareSprite.scale.set(pulseScale, pulseScale, 1.0);

      // Spark Particles Spherical Drift (GPU Matrix Transform)
      sparkSystem.rotation.y += 0.08 * dt;
      sparkSystem.rotation.x = Math.sin(time * 0.5) * 0.05;
      sparkSystem.scale.setScalar(1.0 + Math.sin(time * 2.0) * 0.06);

      composer.render();
    };

    animate();

    const handleVisibilityChange = () => {
      isTabVisible = !document.hidden;
      if (isTabVisible) {
        clock.getDelta(); // Reset clock delta after being backgrounded
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    const handleResize = () => {
      if (!container) return;
      camera.aspect = container.clientWidth / container.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(container.clientWidth, container.clientHeight);
      composer.setSize(container.clientWidth, container.clientHeight);
      bloomPass.resolution.set(Math.floor(container.clientWidth * 0.5), Math.floor(container.clientHeight * 0.5));
    };
    window.addEventListener('resize', handleResize);

    return () => {
      if (animId) cancelAnimationFrame(animId);
      window.removeEventListener('resize', handleResize);
      document.removeEventListener('visibilitychange', handleVisibilityChange);

      // Complete resource disposal
      orbGeo.dispose();
      orbMat.dispose();
      flareTexture.dispose();
      flareMat.dispose();
      sparkGeo.dispose();
      sparkMat.dispose();
      whiteStarGeo.dispose();
      whiteStarMat.dispose();
      blueStarGeo.dispose();
      blueStarMat.dispose();
      composer.dispose();
      renderer.dispose();

      if (container.contains(renderer.domElement)) {
        container.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div
      ref={containerRef}
      style={{
        width: '100%',
        height: '100%',
        position: 'relative',
        backgroundColor: '#040814',
        overflow: 'hidden'
      }}
    />
  );
}

