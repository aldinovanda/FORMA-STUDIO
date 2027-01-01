import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

interface ModelViewerProps {
  glbUrl: string | null;
  wireframe: boolean;
  sourceUrl?: string | null;
}
type View = "iso" | "front" | "right" | "top";
interface ViewerContext {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  grid: THREE.GridHelper;
  root: THREE.Object3D | null;
  clayMaterial: THREE.MeshStandardMaterial;
  invalidate: () => void;
  fit: (view: View) => void;
}

function releaseModel(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();
  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    geometries.add(obj.geometry);
    for (const material of Array.isArray(obj.material) ? obj.material : [obj.material]) {
      materials.add(material);
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) textures.add(value);
    }
  });
  textures.forEach((texture) => texture.dispose());
  materials.forEach((material) => material.dispose());
  geometries.forEach((geometry) => geometry.dispose());
}
function setWire(root: THREE.Object3D, enabled: boolean) {
  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    for (const material of Array.isArray(obj.material) ? obj.material : [obj.material]) {
      if ("wireframe" in material) (material as THREE.MeshStandardMaterial).wireframe = enabled;
    }
  });
}

export function ModelViewer({ glbUrl, wireframe, sourceUrl }: ModelViewerProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const context = useRef<ViewerContext | null>(null);
  const wireRef = useRef(wireframe);
  const [status, setStatus] = useState("No model revision yet");
  const [gridVisible, setGridVisible] = useState(true);
  const [view, setView] = useState<View>("iso");
  const [clay, setClay] = useState(false);
  const [showSource, setShowSource] = useState(false);
  const displayUrl = showSource && sourceUrl ? sourceUrl : glbUrl;
  useEffect(() => { setShowSource(false); }, [glbUrl]);

  useEffect(() => {
    const container = host.current;
    if (!container) return;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x111720);
    const camera = new THREE.PerspectiveCamera(42, 1, 0.001, 50);
    camera.position.set(0.35, 0.28, 0.42);
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "low-power" });
    } catch {
      setStatus("WebGL unavailable. Open the editable model in Blender.");
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(renderer.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = false; // render only on interaction, asset load or resize
    controls.target.set(0, 0.07, 0);
    scene.add(new THREE.HemisphereLight(0xf6f8ff, 0x344253, 1.5));
    const key = new THREE.DirectionalLight(0xffffff, 2.0);
    key.position.set(0.8, 1.2, 1.0);
    const rim = new THREE.DirectionalLight(0xdbe8ff, 1.0);
    rim.position.set(-0.9, 0.7, -0.8);
    scene.add(key, rim);
    const grid = new THREE.GridHelper(1, 20, 0x3f5164, 0x263341);
    scene.add(grid);

    let frame: number | null = null;
    let disposed = false;
    const invalidate = () => {
      if (disposed || frame !== null) return;
      frame = requestAnimationFrame(() => {
        frame = null;
        if (!disposed) renderer.render(scene, camera);
      });
    };
    const clayMaterial = new THREE.MeshStandardMaterial({ color: 0xb6b6b6, roughness: 0.65, metalness: 0 });
    const ctx: ViewerContext = {
      scene, camera, controls, grid, root: null, invalidate, clayMaterial,
      fit: (targetView) => {
        const box = ctx.root ? new THREE.Box3().setFromObject(ctx.root) : new THREE.Box3(new THREE.Vector3(-0.1, 0, -0.1), new THREE.Vector3(0.1, 0.2, 0.1));
        const sphere = box.getBoundingSphere(new THREE.Sphere());
        const radius = Math.max(sphere.radius, 0.005);
        const verticalFov = THREE.MathUtils.degToRad(camera.fov);
        const horizontalFov = 2 * Math.atan(Math.tan(verticalFov / 2) * camera.aspect);
        const distance = radius / Math.sin(Math.min(verticalFov, horizontalFov) / 2) * 1.18;
        const dirs: Record<View, THREE.Vector3> = {
          iso: new THREE.Vector3(1.1, 0.8, 1.4), front: new THREE.Vector3(0, 0, 1),
          right: new THREE.Vector3(1, 0, 0), top: new THREE.Vector3(0, 1, 0.0001),
        };
        camera.position.copy(sphere.center).addScaledVector(dirs[targetView].normalize(), distance);
        camera.near = Math.max(radius / 1000, 0.00001);
        camera.far = Math.max(distance * 100, 10);
        camera.updateProjectionMatrix();
        controls.target.copy(sphere.center);
        controls.minDistance = radius * 0.05;
        controls.maxDistance = Math.max(distance * 10, 1);
        controls.update();
        invalidate();
      },
    };
    context.current = ctx;
    const resize = () => {
      const width = Math.max(1, container.clientWidth);
      const height = Math.max(1, container.clientHeight);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height);
      invalidate();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(container);
    controls.addEventListener("change", invalidate);
    resize();
    controls.update();
    invalidate();

    return () => {
      disposed = true;
      if (frame !== null) cancelAnimationFrame(frame);
      observer.disconnect();
      controls.removeEventListener("change", invalidate);
      controls.dispose();
      if (ctx.root) { scene.remove(ctx.root); releaseModel(ctx.root); ctx.root = null; }
      grid.geometry.dispose();
      for (const material of Array.isArray(grid.material) ? grid.material : [grid.material]) material.dispose();
      clayMaterial.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      context.current = null;
    };
  }, []);

  useEffect(() => {
    const ctx = context.current;
    if (!ctx) return;
    let canceled = false;
    if (!displayUrl) {
      setStatus("Generate a model to inspect the local GLB.");
      return;
    }
    setStatus("Loading local model…");
    new GLTFLoader().load(displayUrl, (gltf) => {
      const root = gltf.scene;
      if (canceled || context.current !== ctx) { releaseModel(root); return; }
      const bounds = new THREE.Box3().setFromObject(root);
      if (bounds.isEmpty()) { releaseModel(root); setStatus("GLB contains no visible geometry."); return; }
      const center = bounds.getCenter(new THREE.Vector3());
      root.position.sub(new THREE.Vector3(center.x, bounds.min.y, center.z));
      ctx.root = root;
      ctx.scene.add(root);
      setWire(root, wireRef.current);
      setView("iso");
      ctx.fit("iso");
      setStatus("Local GLB preview · final material and lighting in Blender");
    }, undefined, () => {
      if (!canceled) setStatus("Unable to load GLB. Check the saved Blender revision.");
    });
    return () => {
      canceled = true;
      if (ctx.root) { ctx.scene.remove(ctx.root); releaseModel(ctx.root); ctx.root = null; ctx.invalidate(); }
    };
  }, [displayUrl]);

  useEffect(() => {
    const ctx = context.current;
    if (ctx) {
      ctx.scene.overrideMaterial = clay && !wireframe ? ctx.clayMaterial : null;
      ctx.invalidate();
    }
  }, [clay, wireframe]);

  useEffect(() => {
    wireRef.current = wireframe;
    const ctx = context.current;
    if (ctx?.root) { setWire(ctx.root, wireframe); ctx.invalidate(); }
  }, [wireframe]);

  useEffect(() => {
    const ctx = context.current;
    if (ctx) { ctx.grid.visible = gridVisible; ctx.invalidate(); }
  }, [gridVisible]);

  const selectView = (v: View) => { setView(v); context.current?.fit(v); };
  return (
    <div className="viewer-wrap">
      <div className="viewer-toolbar">
        <div className="row"><span className="viewport-label">MODEL / VIEWPORT</span><span className="tier-tag">{wireframe ? "Wireframe" : clay ? "Clay" : "Material"}</span></div>
        <div className="row">
          {(["iso", "front", "right", "top"] as const).map((v) => <button key={v} type="button" className={`view-control ${view === v ? "selected" : ""}`} onClick={() => selectView(v)} aria-pressed={view === v}>{v === "iso" ? "3/4" : v}</button>)}
          <button type="button" className={`view-control ${clay ? "selected" : ""}`} onClick={() => setClay(v => !v)} aria-pressed={clay}>Clay</button>
          {sourceUrl && <button type="button" className={`view-control ${showSource ? "selected" : ""}`} onClick={() => setShowSource(v => !v)} aria-pressed={showSource}>{showSource ? "Original mesh" : "Refined mesh"}</button>}
          <button type="button" className="view-control" onClick={() => context.current?.fit(view)}>Fit</button>
          <button type="button" className={`view-control ${gridVisible ? "selected" : ""}`} onClick={() => setGridVisible((v) => !v)} aria-pressed={gridVisible}>Grid</button>
        </div>
      </div>
      <div ref={host} className="viewer-canvas" aria-label="3D GLB Model Preview" />
      <div className="viewer-caption"><span>{status}</span><span>Drag to orbit · scroll to zoom</span></div>
    </div>
  );
}
