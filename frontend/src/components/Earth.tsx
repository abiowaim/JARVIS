import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { RotateCcw } from 'lucide-react';
import { useStore } from '../store/store';
import { getAnalyser, hasRealAudio } from '../lib/audio';

// Compact coarse landmass grid: 72 cols (5° lon each, -180..180) x 36 rows
// (5° lat each, +87.5..-87.5). '#' = land. Hand-encoded approximation —
// recognisable continents without shipping a geo dataset.
const LAND = [
  '                                                                        ',
  '      ####            #  ##                                             ',
  '   ##########       #######      #############                          ',
  '  ############     #########  #####################  ##                 ',
  ' #############    ############################### #####               ',
  '  ###########      #############################  ######               ',
  '   #########        ###########################    ####                ',
  '    #######          #########################      ##                 ',
  '     #####            #######################        #                 ',
  '      ####             #####################                            ',
  '       ###              ###################          ##                 ',
  '        ##               #################          ####                ',
  '         #                ###############          ######               ',
  '          ##               #############          ########              ',
  '           ###              ###########          ##########             ',
  '            ####             #########            ########              ',
  '             #####            #######              ######               ',
  '              #####            #####                ####                ',
  '               ####             ###                  ##                 ',
  '                ###              #                                      ',
  '                ###                                                     ',
  '                 ##                                                     ',
  '                 ##                                                     ',
  '                  #                                                     ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
  '                                                                        ',
];
// The grid above is intentionally coarse; enrich it with explicit continent
// seed boxes (lat/lon ranges) so South America / Africa / Australia read well.
const SEEDS: Array<[number, number, number, number]> = [
  // [latMin, latMax, lonMin, lonMax]
  [50, 72, -168, -52], [25, 50, -125, -66], [15, 32, -118, -86], [7, 18, -92, -77],
  [-5, 12, -79, -50], [-22, -5, -72, -40], [-40, -22, -73, -55], [-55, -40, -73, -65],
  [60, 71, -22, -12], [43, 60, -10, 30], [36, 46, -10, 30], [55, 70, 30, 180],
  [45, 55, 30, 140], [35, 45, 45, 125], [20, 35, 60, 122], [8, 28, 68, 89],
  [5, 22, 92, 108], [-8, 6, 95, 141], [30, 46, 129, 146],
  [15, 32, -17, 35], [0, 15, -17, 42], [-18, 0, 12, 40], [-35, -18, 16, 33],
  [-39, -12, 113, 154], [-47, -34, 166, 178], [50, 59, -6, 2],
];
function isLand(lat: number, lon: number): boolean {
  const row = Math.floor((90 - lat) / 5);
  const col = Math.floor((lon + 180) / 5);
  if (LAND[row]?.[col] === '#') return true;
  // seed boxes with a deterministic edge falloff so coasts aren't rectangles
  for (const [a, b, c, d] of SEEDS) {
    if (lat >= a && lat <= b && lon >= c && lon <= d) {
      const edge = Math.min(lat - a, b - lat, (lon - c) / 2, (d - lon) / 2);
      const n = Math.sin(lat * 12.9898 + lon * 78.233) * 43758.5453;
      if (edge > 2.2 || (n - Math.floor(n)) < edge / 2.2) return true;
    }
  }
  return false;
}
const CITIES: Array<[string, number, number]> = [
  ['Lahore', 31.55, 74.34], ['London', 51.5, -0.12], ['New York', 40.71, -74.0],
  ['Tokyo', 35.68, 139.69], ['Sydney', -33.87, 151.21], ['Dubai', 25.2, 55.27],
  ['Paris', 48.85, 2.35], ['Singapore', 1.35, 103.82], ['São Paulo', -23.55, -46.63],
  ['Cairo', 30.04, 31.24], ['Moscow', 55.76, 37.62], ['Los Angeles', 34.05, -118.24],
];
function llToVec(lat: number, lon: number, r: number): THREE.Vector3 {
  const phi = ((90 - lat) * Math.PI) / 180;
  const theta = ((lon + 180) * Math.PI) / 180;
  return new THREE.Vector3(
    -r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
}
const STATE_STYLE: Record<string, { color: number; speed: number }> = {
  idle: { color: 0x00f0ff, speed: 0.05 },
  listening: { color: 0x00ffcc, speed: 0.12 },
  thinking: { color: 0x0077ff, speed: 0.3 },
  speaking: { color: 0x00f0ff, speed: 0.16 },
  error: { color: 0xff4567, speed: 0.02 },
};

export default function Earth() {
  const mountRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const resetRef = useRef<() => void>(() => {});
  const aiState = useStore((s) => s.aiState);
  const stateRef = useRef(aiState);
  stateRef.current = aiState;

  useEffect(() => {
    const mount = mountRef.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    mount.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
    let dist = 3.4; camera.position.set(0, 0.35, dist); camera.lookAt(0, 0, 0);
    const globe = new THREE.Group(); scene.add(globe);
    const R = 1;

    // Point-cloud continents
    const pts: number[] = [];
    for (let lat = -58; lat <= 84; lat += 1.15) {
      const step = 1.15 / Math.max(0.25, Math.cos((lat * Math.PI) / 180));
      for (let lon = -180; lon < 180; lon += step) {
        const jLat = lat + (Math.random() - 0.5) * 0.7;
        const jLon = lon + (Math.random() - 0.5) * 0.7;
        if (isLand(jLat, jLon)) { const v = llToVec(jLat, jLon, R); pts.push(v.x, v.y, v.z); }
      }
    }
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3));
    const pMat = new THREE.PointsMaterial({ color: 0x00f0ff, size: 0.014, transparent: true, opacity: 0.92, depthWrite: false });
    globe.add(new THREE.Points(pGeo, pMat));

    // Ocean inner sphere (occludes back-face points, deep navy)
    globe.add(new THREE.Mesh(
      new THREE.SphereGeometry(R * 0.985, 48, 48),
      new THREE.MeshBasicMaterial({ color: 0x04101f, transparent: true, opacity: 0.88 })));

    // Lat/long wireframe
    const wireMat = new THREE.LineBasicMaterial({ color: 0x0077ff, transparent: true, opacity: 0.28 });
    for (let lat = -75; lat <= 75; lat += 15) {
      const ring: THREE.Vector3[] = [];
      for (let lon = 0; lon <= 360; lon += 4) ring.push(llToVec(lat, lon - 180, R * 1.002));
      globe.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ring), wireMat));
    }
    for (let lon = -180; lon < 180; lon += 15) {
      const ring: THREE.Vector3[] = [];
      for (let lat = -90; lat <= 90; lat += 4) ring.push(llToVec(lat, lon, R * 1.002));
      globe.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ring), wireMat));
    }

    // Atmosphere glow (fresnel shader, back side)
    const atmo = new THREE.Mesh(
      new THREE.SphereGeometry(R * 1.22, 48, 48),
      new THREE.ShaderMaterial({
        vertexShader: 'varying vec3 vN; void main(){ vN = normalize(normalMatrix * normal); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
        fragmentShader: 'uniform vec3 uColor; varying vec3 vN; void main(){ float i = pow(0.68 - dot(vN, vec3(0,0,1.0)), 3.0); gl_FragColor = vec4(uColor, 1.0) * i * 1.6; }',
        uniforms: { uColor: { value: new THREE.Color(0x0077ff) } },
        blending: THREE.AdditiveBlending, side: THREE.BackSide, transparent: true, depthWrite: false,
      }));
    scene.add(atmo);

    // City markers + arcs with travelling pulses
    const cityVecs = CITIES.map(([, la, lo]) => llToVec(la, lo, R * 1.01));
    const cGeo = new THREE.BufferGeometry().setFromPoints(cityVecs);
    globe.add(new THREE.Points(cGeo, new THREE.PointsMaterial({ color: 0xe4f7ff, size: 0.035, transparent: true, opacity: 0.95 })));
    const arcs: Array<{ curve: THREE.QuadraticBezierCurve3; pulse: THREE.Mesh; t: number; speed: number }> = [];
    const arcMat = new THREE.LineBasicMaterial({ color: 0x00f0ff, transparent: true, opacity: 0.4 });
    for (let i = 0; i < 14; i++) {
      const a = cityVecs[Math.floor(Math.random() * cityVecs.length)];
      const b = cityVecs[Math.floor(Math.random() * cityVecs.length)];
      if (a === b) continue;
      const mid = a.clone().add(b).multiplyScalar(0.5).normalize().multiplyScalar(R * (1.25 + a.distanceTo(b) * 0.22));
      const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
      globe.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(48)), arcMat));
      const pulse = new THREE.Mesh(new THREE.SphereGeometry(0.012, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0x00ffcc }));
      globe.add(pulse);
      arcs.push({ curve, pulse, t: Math.random(), speed: 0.12 + Math.random() * 0.25 });
    }

    // Orbiting particles + technical rings
    const orb: number[] = [];
    for (let i = 0; i < 420; i++) {
      const r = 1.35 + Math.random() * 0.75, th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
      orb.push(r * Math.sin(ph) * Math.cos(th), r * Math.cos(ph) * 0.55, r * Math.sin(ph) * Math.sin(th));
    }
    const oGeo = new THREE.BufferGeometry();
    oGeo.setAttribute('position', new THREE.Float32BufferAttribute(orb, 3));
    const orbitPts = new THREE.Points(oGeo, new THREE.PointsMaterial({ color: 0x87a9c4, size: 0.01, transparent: true, opacity: 0.55 }));
    scene.add(orbitPts);
    const rings: THREE.LineLoop[] = [];
    [[1.32, 0.5, 0.2], [1.45, -0.35, 0.9], [1.58, 1.15, -0.4]].forEach(([r, rx, rz], i) => {
      const seg: THREE.Vector3[] = [];
      for (let a = 0; a < 128; a++) { const t = (a / 128) * Math.PI * 2; seg.push(new THREE.Vector3(Math.cos(t) * r, 0, Math.sin(t) * r)); }
      const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(seg),
        new THREE.LineBasicMaterial({ color: i === 1 ? 0x0077ff : 0x00f0ff, transparent: true, opacity: 0.35 }));
      ring.rotation.set(rx, 0, rz); scene.add(ring); rings.push(ring);
    });

    // Interaction: drag rotate with inertia, wheel zoom
    let dragging = false, px = 0, py = 0, vx = 0, vy = 0, rotX = 0.32, rotY = -0.6;
    const el = renderer.domElement;
    el.style.cursor = 'grab'; el.style.touchAction = 'none';
    const down = (e: PointerEvent) => { dragging = true; px = e.clientX; py = e.clientY; el.setPointerCapture(e.pointerId); el.style.cursor = 'grabbing'; };
    const move = (e: PointerEvent) => {
      if (!dragging) return;
      vy = (e.clientX - px) * 0.005; vx = (e.clientY - py) * 0.005;
      rotY += vy; rotX = THREE.MathUtils.clamp(rotX + vx, -1.2, 1.2);
      px = e.clientX; py = e.clientY;
    };
    const up = () => { dragging = false; el.style.cursor = 'grab'; };
    const wheel = (e: WheelEvent) => { e.preventDefault(); dist = THREE.MathUtils.clamp(dist + e.deltaY * 0.0022, 2.1, 5.2); };
    el.addEventListener('pointerdown', down); el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up); el.addEventListener('wheel', wheel, { passive: false });
    resetRef.current = () => { rotX = 0.32; rotY = -0.6; dist = 3.4; vx = vy = 0; };

    const resize = () => {
      const w = mount.clientWidth || 400, h = mount.clientHeight || 400;
      renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
      const c = canvasRef.current;
      if (c) { c.width = w * devicePixelRatio; c.height = h * devicePixelRatio; }
    };
    resize();
    const ro = new ResizeObserver(resize); ro.observe(mount);

    const targetColor = new THREE.Color(0x00f0ff);
    let raf = 0; const clock = new THREE.Clock();
    const freq = new Uint8Array(256);
    const drawVisualizer = (t: number) => {
      const c = canvasRef.current; if (!c) return;
      const g = c.getContext('2d'); if (!g) return;
      const w = c.width, h = c.height, cx = w / 2, cy = h / 2;
      g.clearRect(0, 0, w, h);
      const baseR = Math.min(w, h) * 0.335;
      const bars = 96;
      const analyser = getAnalyser();
      const real = hasRealAudio() && analyser;
      if (real) analyser.getByteFrequencyData(freq);
      const st = stateRef.current;
      for (let i = 0; i < bars; i++) {
        let v: number;
        if (real) {
          v = freq[Math.floor((i / bars) * 90)] / 255; // measured mic FFT
        } else {
          // Simulated fallback (no real audio source): level follows the
          // speaking/thinking state only. Not measured audio.
          const amp = st === 'speaking' ? 0.55 : st === 'thinking' ? 0.3 : st === 'listening' ? 0.18 : 0.07;
          v = amp * (0.5 + 0.5 * Math.sin(t * 6 + i * 0.55)) * (0.6 + 0.4 * Math.sin(t * 2.3 + i * 1.7));
        }
        const a = (i / bars) * Math.PI * 2 - Math.PI / 2;
        const len = 4 * devicePixelRatio + v * Math.min(w, h) * 0.085;
        g.strokeStyle = st === 'error' ? 'rgba(255,69,103,0.85)' : 'rgba(0,240,255,0.75)';
        g.lineWidth = 2 * devicePixelRatio;
        g.beginPath();
        g.moveTo(cx + Math.cos(a) * baseR, cy + Math.sin(a) * baseR);
        g.lineTo(cx + Math.cos(a) * (baseR + len), cy + Math.sin(a) * (baseR + len));
        g.stroke();
      }
    };
    const animate = () => {
      raf = requestAnimationFrame(animate);
      const dt = Math.min(clock.getDelta(), 0.05);
      const t = clock.elapsedTime;
      const style = STATE_STYLE[stateRef.current] || STATE_STYLE.idle;
      targetColor.setHex(style.color);
      pMat.color.lerp(targetColor, 0.06);
      (atmo.material as THREE.ShaderMaterial).uniforms.uColor.value.lerp(
        new THREE.Color(style.color).multiplyScalar(0.55), 0.06);
      if (!dragging) { rotY += vy + style.speed * dt; rotX += vx; vx *= 0.94; vy *= 0.94; }
      globe.rotation.set(rotX, rotY, 0);
      rings.forEach((r, i) => { r.rotation.y += dt * (0.08 + i * 0.05) * (stateRef.current === 'thinking' ? 3 : 1); });
      orbitPts.rotation.y -= dt * 0.02;
      arcs.forEach((a) => { a.t = (a.t + dt * a.speed) % 1; a.pulse.position.copy(a.curve.getPoint(a.t)); });
      camera.position.z += (dist - camera.position.z) * 0.08;
      drawVisualizer(t);
      renderer.render(scene, camera);
    };
    animate();
    return () => {
      cancelAnimationFrame(raf); ro.disconnect();
      el.removeEventListener('pointerdown', down); el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up); el.removeEventListener('wheel', wheel);
      renderer.dispose(); mount.removeChild(el);
      scene.traverse((o: any) => { o.geometry?.dispose?.(); o.material?.dispose?.(); });
    };
  }, []);

  return (
    <div className="earth-wrap">
      <div className="earth-mount" ref={mountRef} />
      <canvas className="earth-viz" ref={canvasRef} />
      <div className={`earth-state state-${aiState}`}>
        <span className="pulse-dot" /> {aiState.toUpperCase()}
      </div>
      <button className="icon-btn earth-reset" title="Reset view" onClick={() => resetRef.current()}>
        <RotateCcw size={15} />
      </button>
      <div className="earth-hint">drag to rotate · scroll to zoom</div>
    </div>
  );
}
