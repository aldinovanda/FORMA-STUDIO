import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

interface ModelViewerProps {
  glbUrl: string | null;
  wireframe: boolean;
}

export function ModelViewer({ glbUrl, wireframe }: ModelViewerProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [status, setStatus] = useState<string>("No model revision yet");
  const modelGroupRef = useRef<THREE.Object3D | null>(null);

  useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0d0e12);

    const camera = new THREE.PerspectiveCamera(
      42,
      Math.max(1, container.clientWidth) / Math.max(1, container.clientHeight),
      0.005,
      50
    );
    camera.position.set(0.22, 0.2, 0.32);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;

    const hemi = new THREE.HemisphereLight(0xf6f8ff, 0x2a2f3a, 1.3);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 1.6);
    key.position.set(0.8, 1.2, 1.0);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xdbe8ff, 0.8);
    rim.position.set(-0.9, 0.7, -0.8);
    scene.add(rim);

    const grid = new THREE.GridHelper(0.6, 12, 0x3a4152, 0x232834);
    scene.add(grid);

    let disposed = false;
    let rafId = 0;

    const animate = () => {
      if (disposed) return;
      rafId = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    const onResize = () => {
      if (!container) return;
      camera.aspect = Math.max(1, container.clientWidth) / Math.max(1, container.clientHeight);
      camera.updateProjectionMatrix();
      renderer.setSize(container.clientWidth, container.clientHeight);
    };
    window.addEventListener("resize", onResize);

    if (glbUrl) {
      setStatus("Loading local GLB preview...");
      const loader = new GLTFLoader();
      loader.load(
        glbUrl,
        (gltf) => {
          if (disposed) return;
          const root = gltf.scene;
          const box = new THREE.Box3().setFromObject(root);
          const center = box.getCenter(new THREE.Vector3());
          const size = box.getSize(new THREE.Vector3());
          const maxDim = Math.max(size.x, size.y, size.z, 0.05);
          root.position.sub(new THREE.Vector3(center.x, box.min.y, center.z));
          scene.add(root);
          modelGroupRef.current = root;

          controls.target.set(0, size.y / 2, 0);
          camera.position.set(maxDim * 1.4, maxDim * 1.1, maxDim * 1.8);
          controls.update();
          setStatus("GLB preview loaded (Blender Cycles is final lighting source of truth)");
        },
        undefined,
        () => {
          if (!disposed) setStatus("Failed to load GLB preview");
        }
      );
    } else {
      setStatus("Generate a parametric model to inspect GLB preview");
    }

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      controls.dispose();
      // Release GPU geometries and materials cleanly on revision switch
      scene.traverse((obj) => {
        if ((obj as THREE.Mesh).isMesh) {
          const mesh = obj as THREE.Mesh;
          mesh.geometry?.dispose();
          const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          mats.forEach((m) => m?.dispose());
        }
      });
      renderer.dispose();
    };
  }, [glbUrl]);

  useEffect(() => {
    const group = modelGroupRef.current;
    if (!group) return;
    group.traverse((obj) => {
      if ((obj as THREE.Mesh).isMesh) {
        const mesh = obj as THREE.Mesh;
        const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        mats.forEach((m) => {
          if ("wireframe" in m) {
            (m as THREE.MeshStandardMaterial).wireframe = wireframe;
          }
        });
      }
    });
  }, [wireframe]);

  return (
    <div className="viewer-wrap">
      <div ref={hostRef} className="viewer-canvas" aria-label="3D GLB Model Preview" />
      <div className="viewer-caption">{status}</div>
    </div>
  );
}
