import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { Canvas, useThree } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { cellWorldPosition, colorOf, isVisible, resampleGrid, sampleElevation, toPlane } from "./geometry.js";

const INITIAL_CAMERA = [0, 0.9, 0.95];

function Surface({ grid, aspect, elevation, textureUrl }) {
  const [texture, setTexture] = useState(null);
  useEffect(() => {
    if (!textureUrl) return undefined;
    let tex;
    new THREE.TextureLoader().load(textureUrl, (t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      tex = t;
      setTexture(t);
    });
    return () => tex?.dispose();
  }, [textureUrl]);

  const geometry = useMemo(() => {
    const g = new THREE.PlaneGeometry(1, aspect, grid.cols - 1, grid.rows - 1);
    const pos = g.attributes.position;
    for (let r = 0; r < grid.rows; r += 1) {
      for (let c = 0; c < grid.cols; c += 1) {
        pos.setZ(r * grid.cols + c, grid.values[r][c] * elevation);
      }
    }
    g.computeVertexNormals();
    return g;
  }, [grid, aspect, elevation]);
  useEffect(() => () => geometry.dispose(), [geometry]);

  return (
    <mesh geometry={geometry} receiveShadow>
      {texture ? <meshStandardMaterial key={texture.uuid} map={texture} roughness={0.85} side={THREE.DoubleSide} />
        : <meshStandardMaterial key="plain" color="#cbd5e1" roughness={0.9} side={THREE.DoubleSide} />}
    </mesh>
  );
}

function CellMesh({ cell, image, grid, elevation, opacity, selected, onSelect, colorBy }) {
  const { width, height } = image;
  const geometry = useMemo(() => {
    const shape = new THREE.Shape(cell.contour.map(([x, y]) => new THREE.Vector2(...toPlane(x, y, width, height))));
    return new THREE.ExtrudeGeometry(shape, { depth: 0.008 + elevation * 0.08, bevelEnabled: false });
  }, [cell.contour, width, height, elevation]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  // Mean surface height along the cell outline (cytoplasm edge), so the cell sits on the
  // slide and its nucleus peak rises through it instead of the cell floating on the peak.
  const rim = cell.contour.reduce((acc, [x, y]) => acc + sampleElevation(grid, x, y, width, height), 0)
    / Math.max(1, cell.contour.length);
  const z = rim * elevation + 0.001;
  return (
    <mesh geometry={geometry} position={[0, 0, z]}
      onClick={(e) => { e.stopPropagation(); onSelect(selected ? null : cell.id); }}>
      <meshStandardMaterial color={colorOf(cell, colorBy)} transparent opacity={selected ? 1 : opacity}
        emissive={selected ? "#ffffff" : "#000000"} emissiveIntensity={selected ? 0.25 : 0} />
    </mesh>
  );
}

/** Keyboard: arrows rotate, +/- zoom, R reset. */
function KeyboardControls({ controlsRef, containerRef, onReset }) {
  const { camera } = useThree();
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;
    const onKey = (e) => {
      const ctl = controlsRef.current;
      if (!ctl) return;
      const offset = camera.position.clone().sub(ctl.target);
      const sph = new THREE.Spherical().setFromVector3(offset);
      const step = 0.12;
      if (e.key === "ArrowLeft") sph.theta -= step;
      else if (e.key === "ArrowRight") sph.theta += step;
      else if (e.key === "ArrowUp") sph.phi = Math.max(0.1, sph.phi - step);
      else if (e.key === "ArrowDown") sph.phi = Math.min(Math.PI / 2 - 0.05, sph.phi + step);
      else if (e.key === "+" || e.key === "=") sph.radius = Math.max(0.3, sph.radius * 0.9);
      else if (e.key === "-" || e.key === "_") sph.radius = Math.min(4, sph.radius * 1.1);
      else if (e.key === "r" || e.key === "R") return onReset();
      else return;
      e.preventDefault();
      camera.position.copy(ctl.target).add(new THREE.Vector3().setFromSpherical(sph));
      ctl.update();
    };
    el.addEventListener("keydown", onKey);
    return () => el.removeEventListener("keydown", onKey);
  }, [camera, controlsRef, containerRef, onReset]);
  return null;
}

const CellSurface3D = forwardRef(function CellSurface3D(
  { data, textureUrl, settings, selectedId, onSelect }, ref) {
  const controlsRef = useRef(null);
  const containerRef = useRef(null);
  const { width, height } = data.image;
  const aspect = height / width;
  const grid = useMemo(() => resampleGrid(data.intensity_grid, settings.density), [data.intensity_grid, settings.density]);
  // Sample cell heights from the full-resolution grid so they don't jump when density changes.
  const fullGrid = data.intensity_grid;

  const reset = () => {
    const ctl = controlsRef.current;
    if (!ctl) return;
    ctl.object.position.set(...INITIAL_CAMERA);
    ctl.target.set(0, 0, 0);
    ctl.update();
  };
  const focus = (cellId) => {
    const ctl = controlsRef.current;
    const cell = data.cells.find((c) => c.id === cellId);
    if (!ctl || !cell) return;
    const [x, y, z] = cellWorldPosition(cell, data.image, fullGrid, settings.elevation);
    ctl.target.set(x, y, z);
    ctl.object.position.set(x, y + 0.22, z + 0.22); // close-up from above at 45°
    ctl.update();
  };
  useImperativeHandle(ref, () => ({ reset, focus }));

  return (
    <div ref={containerRef} className="canvas-3d" tabIndex={0}
      aria-label="3D cell view. Use arrow keys to rotate, plus and minus to zoom, R to reset.">
      <Canvas camera={{ position: INITIAL_CAMERA, fov: 45, near: 0.01, far: 20 }} dpr={[1, 2]}
        onPointerMissed={() => onSelect(null)}>
        <color attach="background" args={["#0f172a"]} />
        <ambientLight intensity={0.55} />
        <directionalLight position={[1, 2, 1.5]} intensity={1.1} />
        <group rotation={[-Math.PI / 2, 0, 0]}>
          <Surface grid={grid} aspect={aspect} elevation={settings.elevation} textureUrl={textureUrl} />
          {data.cells.filter((c) => isVisible(c, settings)).map((c) => (
            <CellMesh key={c.id} cell={c} image={data.image} grid={fullGrid} elevation={settings.elevation}
              opacity={settings.opacity} selected={c.id === selectedId} onSelect={onSelect} colorBy={settings.colorBy} />
          ))}
        </group>
        <OrbitControls ref={controlsRef} makeDefault enableDamping maxPolarAngle={Math.PI / 2 - 0.05}
          minDistance={0.3} maxDistance={4} />
        <KeyboardControls controlsRef={controlsRef} containerRef={containerRef} onReset={reset} />
      </Canvas>
    </div>
  );
});

export default CellSurface3D;
