import { Suspense, useMemo } from 'react'
import { Canvas } from '@react-three/fiber'
import { OrbitControls, Line, PerspectiveCamera, Text, useGLTF } from '@react-three/drei'
import * as THREE from 'three'
import type { Result, SimulationRequest } from '../types'

type Props = { config: SimulationRequest; result?: Result; mode: 'layout' | 'cfd'; clip: number }
type Vec3 = [number, number, number]

type MaterialProps = { color: string; plane: THREE.Plane; transparent?: boolean; opacity?: number; metalness?: number; roughness?: number; emissive?: string; emissiveIntensity?: number }

export function SceneView({ config, result, mode, clip }: Props) {
  const l = config.chassis.length_mm / 1000
  const w = config.chassis.width_mm / 1000
  const h = config.chassis.height_mm / 1000
  const diagonal = Math.hypot(l, w, h)
  const cameraDistance = Math.max(0.48, diagonal * 1.15)
  const cameraPosition: Vec3 = [cameraDistance * 0.72, cameraDistance * 0.56, cameraDistance * 0.76]
  return <div className="scene-shell"><Canvas gl={{ antialias: true, localClippingEnabled: true }}><PerspectiveCamera makeDefault position={cameraPosition} fov={42} /><color attach="background" args={['#0a0f17']} /><ambientLight intensity={1.55} /><directionalLight position={[2, 3, 4]} intensity={2.2} /><directionalLight position={[-2, -1, 1]} intensity={0.7} color="#79c9ff" /><Scene config={config} result={result} mode={mode} clip={clip} /><OrbitControls makeDefault enableDamping target={[0, 0, 0.01]} /></Canvas><div className="axis-label"><span className="axis-x">X</span><span className="axis-y">Y</span><span className="axis-z">Z</span></div><div className="scene-hud"><span className="live-dot" /> {mode === 'cfd' ? 'CFD FIELD / STREAMLINES' : 'S300 PRO / A4 LAYOUT'} <span className="hud-unit">SI / m</span></div></div>
}

function Scene({ config, result, mode, clip }: Props) {
  const l = config.chassis.length_mm / 1000
  const w = config.chassis.width_mm / 1000
  const h = config.chassis.height_mm / 1000
  // Objects live in a chassis-centered group, so express the clip plane in world coordinates.
  // clip=0.5 should bisect the chassis at world x=0 rather than clipping at its far edge.
  const plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), (0.5 - clip) * l)
  const cpu = config.hardware.cpu_position_mm
  const gpu = config.hardware.gpu_position_mm
  const psu = config.hardware.psu_position_mm
  const gpuSize: Vec3 = [config.hardware.gpu_length_mm / 1000, config.hardware.gpu_width_mm / 1000, config.hardware.gpu_height_mm / 1000]
  const psuSize: Vec3 = [config.hardware.psu_length_mm / 1000, config.hardware.psu_width_mm / 1000, config.hardware.psu_height_mm / 1000]
  const origin = (v: { x: number; y: number; z: number }): Vec3 => [v.x / 1000, v.y / 1000, v.z / 1000]
  const centerOf = (v: { x: number; y: number; z: number }, size: Vec3): Vec3 => [(v.x / 1000) + size[0] / 2, (v.y / 1000) + size[1] / 2, (v.z / 1000) + size[2] / 2]
  // S300 Pro is an A4 sandwich chassis.  The Mini-ITX board is vertical on
  // the motherboard side, the GPU sits on the opposite side through a riser,
  // and the SFX-L PSU occupies the forward bay.
  const useImportedAssets = true
  return <group position={[-l / 2, -w / 2, -h / 2]}>
    {!useImportedAssets && <ChassisModel length={l} width={w} height={h} plane={plane} />}
    {useImportedAssets && <Suspense fallback={null}>
      {/* glTF is Y-up. Rotate the exported S300 Pro into the shared
          x=length, y=depth, z=height case frame, centered at [l/2, w/2, h/2]. */}
      <GltfAsset url="/models/s300-pro.glb" position={[l / 2, w / 2, h / 2]} fitSize={[l, w, h]} rotation={[Math.PI / 2, 0, 0]} plane={plane} />
    </Suspense>}
    {/* The shared envelope stays visible while the perforated chassis asset is
        inspected. It makes the exact CAD coordinate frame obvious through the
        open mesh and gives the assembly checker the same visual reference. */}
    <mesh position={[l / 2, w / 2, h / 2]}>
      <boxGeometry args={[l, w, h]} />
      <meshBasicMaterial color="#63c9f5" wireframe transparent opacity={0.12} />
    </mesh>
    {useImportedAssets && <Suspense fallback={null}>
      {/* The board asset is already authored in the shared X/Z board plane. */}
      <GltfAsset url="/models/motherboard.glb" position={[0.217, 0.009, 0.103]} fitSize={[0.170, 0.002, 0.170]} rotation={[0, 0, 0]} plane={plane} />
    </Suspense>}
    {!useImportedAssets && <CpuCooler origin={origin(cpu)} plane={plane} watts={config.thermal.cpu_watts} />}
    {useImportedAssets && <Suspense fallback={null}>
      <GltfAsset url="/models/cpu.glb" position={centerOf(cpu, [0.095, 0.053, 0.095])} fitSize={[0.095, 0.053, 0.095]} rotation={[Math.PI / 2, 0, 0]} plane={plane} />
    </Suspense>}
    {!useImportedAssets && <GpuModel origin={origin(gpu)} size={gpuSize} plane={plane} label={config.hardware.gpu_name} />}
    {useImportedAssets && <Suspense fallback={null}>
      {/* The Palit bracket is at the asset's local X=0 end. Flip it so the
          bracket exits through the S300 Pro rear expansion slots at X=max. */}
      <GltfAsset url="/models/gpu.glb" position={centerOf(gpu, [gpuSize[0], gpuSize[2], gpuSize[1]])} fitSize={[gpuSize[0], gpuSize[2], gpuSize[1]]} rotation={[0, 0, Math.PI]} plane={plane} />
    </Suspense>}
    {!useImportedAssets && <PsuModel origin={origin(psu)} size={psuSize} plane={plane} label={config.hardware.psu_name} />}
    {useImportedAssets && <Suspense fallback={null}>
      <GltfAsset url="/models/psu.glb" position={centerOf(psu, [psuSize[0], psuSize[2], psuSize[1]])} fitSize={[psuSize[0], psuSize[2], psuSize[1]]} rotation={[Math.PI / 2, 0, 0]} plane={plane} />
    </Suspense>}
    <A4MidplaneAndRiser length={l} width={w} height={h} plane={plane} />
    <Suspense fallback={null}><PanelFans length={l} width={w} height={h} plane={plane} /></Suspense>
    <RearInterface config={config} length={l} plane={plane} />
    {mode === 'cfd' && result?.streamlines.lines.map((line, index) => <Line key={index} points={line.map(([x, y, z]) => [x, y, z] as Vec3)} vertexColors={line.map(([, , , t]) => temperatureColor(t ?? 30, result.streamlines.temperature_range_c))} lineWidth={0.9} transparent opacity={0.78} />)}
    {mode === 'cfd' && result?.streamlines.isosurfaces.map((surface, index) => <Line key={`iso-${index}`} points={surface.vertices.map(([x, y, z]) => [x, y, z] as Vec3)} color={temperatureColor(surface.level_c, result.streamlines.temperature_range_c)} lineWidth={1.2} transparent opacity={0.45} />)}
    {mode === 'layout' && <Text position={[origin(cpu)[0] + .0375, origin(cpu)[1] + .0375, origin(cpu)[2] + .061]} fontSize={.012} color="#b9e9ff">CPU {config.thermal.cpu_watts}W</Text>}
  </group>
}


type GltfAssetProps = {
  url: string
  position: Vec3
  plane: THREE.Plane
  scale?: number
  fitSize?: Vec3
  rotation?: Vec3
  uniformScale?: boolean
}

function GltfAsset({ url, position, plane, scale = 1, fitSize, rotation = [0, 0, 0], uniformScale = false }: GltfAssetProps) {
  const { scene } = useGLTF(url)
  const asset = useMemo(() => {
    const root = new THREE.Group()
    const clone = scene.clone(true)
    clone.traverse(node => {
      node.matrixAutoUpdate = true
      node.matrixWorldNeedsUpdate = true
    })
    root.add(clone)
    root.rotation.set(rotation[0], rotation[1], rotation[2])
    root.scale.setScalar(scale)
    root.updateMatrixWorld(true)
    if (fitSize) {
      // Assets are authored in local x/y/z and then rotated into the A4
      // sandwich case. For the quarter-turn used here, local y maps to world
      // z and local z maps to world y. Scale in local axes so the final world
      // envelope matches the CFD manifest; manufacturer CAD assets use
      // uniformScale so mounting hole spacing is never distorted.
      const local = new THREE.Box3().setFromObject(clone).getSize(new THREE.Vector3())
      const quarterTurnX = Math.abs(Math.abs(rotation[0]) - Math.PI / 2) < 1e-4 && Math.abs(rotation[1]) < 1e-4 && (Math.abs(rotation[2]) < 1e-4 || Math.abs(Math.abs(rotation[2]) - Math.PI) < 1e-4)
      if (uniformScale) {
        const rotX = Math.max(local.x, 1e-6)
        const rotY = Math.max(quarterTurnX ? local.z : local.y, 1e-6)
        const isoScale = Math.min(fitSize[0] / rotX, fitSize[1] / rotY)
        root.scale.multiplyScalar(isoScale)
      } else {
        const targetScale = quarterTurnX
          ? new THREE.Vector3(fitSize[0] / Math.max(local.x, 1e-6), fitSize[2] / Math.max(local.y, 1e-6), fitSize[1] / Math.max(local.z, 1e-6))
          : new THREE.Vector3(fitSize[0] / Math.max(local.x, 1e-6), fitSize[1] / Math.max(local.y, 1e-6), fitSize[2] / Math.max(local.z, 1e-6))
        root.scale.multiply(targetScale)
      }
      root.updateMatrixWorld(true)
      const fitted = new THREE.Box3().setFromObject(root)
      const center = fitted.getCenter(new THREE.Vector3())
      root.position.set(-center.x, -center.y, -center.z)
    }
    root.traverse(node => {
      const mesh = node as THREE.Mesh
      if (!mesh.isMesh) return
        mesh.visible = true
        mesh.frustumCulled = false
      const hasMaterialArray = Array.isArray(mesh.material)
      const materials: THREE.Material[] = hasMaterialArray ? mesh.material as THREE.Material[] : [mesh.material as THREE.Material]
      const clonedMaterials = materials.map((material: THREE.Material) => {
        const cloned = material.clone()
        // Keep imported hardware visible in the base layout. CFD clipping is applied to
        // the procedural field, while the physical glTF parts stay inspectable as solids.
        cloned.clippingPlanes = []
        cloned.clipShadows = false
        if ('emissive' in cloned) {
          const standard = cloned as THREE.MeshStandardMaterial
          // Preserve the Blender-authored per-part colors. Recoloring every mesh
          // into one palette hid the heatpipes, fins, grilles, labels and I/O details.
          standard.metalness = Math.min(standard.metalness, 0.45)
          standard.roughness = Math.max(standard.roughness, 0.42)
          standard.transparent = false
          standard.opacity = 1
          standard.side = THREE.DoubleSide
        }
        return cloned
      })
      // Keep a single material as a material object. Assigning a one-item array
      // to geometry without groups makes Three.js skip the mesh draw call.
      mesh.material = hasMaterialArray ? clonedMaterials : clonedMaterials[0]
    })
    return root
  }, [scene, url, scale, fitSize?.join(','), rotation.join(','), uniformScale, plane.constant])
  return <group position={position}><primitive object={asset} /></group>
}

function A4MidplaneAndRiser({ length, width, height, plane }: { length: number; width: number; height: number; plane: THREE.Plane }) {
  // Matches GeometryBuilder's a4_midplane and pcie_riser coordinates in metres.
  const midplaneLength = Math.max(0.01, length - 0.01)
  const midplaneThickness = 0.002
  const midplaneZ0 = 0.0175
  const midplaneHeight = Math.max(0.01, height - 0.035)
  const midplaneY = width * 0.49 + midplaneThickness / 2
  const midplaneZ = midplaneZ0 + midplaneHeight / 2

  const bottomFanSize = Math.min(0.092, width - 0.01, length - 0.02)
  const bottomFanX = (length - bottomFanSize) / 2
  const riserX = Math.min(bottomFanX + bottomFanSize + 0.005, length - 0.015)
  const riserLength = Math.min(0.089, Math.max(0.01, length - 0.015 - riserX))
  const riserY = 0.011
  const riserDepth = Math.min(0.061, Math.max(0.004, width - 0.016))
  const riserZ = 0.008
  const riserHeight = 0.008
  const riserCenter: Vec3 = [riserX + riserLength / 2, riserY + riserDepth / 2, riserZ + riserHeight / 2]

  return <group>
    {/* A4 midplane spine separating motherboard/PSU bay from the GPU bay */}
    <mesh position={[length / 2, midplaneY, midplaneZ]}>
      <boxGeometry args={[midplaneLength, midplaneThickness, midplaneHeight]} />
      <meshStandardMaterial color="#6d8ba3" transparent opacity={0.32} metalness={0.58} roughness={0.34} clippingPlanes={[plane]} />
    </mesh>
    <mesh position={[length / 2, midplaneY, midplaneZ]}>
      <boxGeometry args={[midplaneLength, midplaneThickness, midplaneHeight]} />
      <meshBasicMaterial color="#9cc2de" wireframe transparent opacity={0.22} />
    </mesh>
    {/* PCIe x16 riser cable routed cleanly under the lower edge of the A4 midplane */}
    <mesh position={riserCenter}>
      <boxGeometry args={[riserLength, riserDepth, riserHeight * 0.45]} />
      <meshStandardMaterial color="#3c2f63" metalness={0.35} roughness={0.48} clippingPlanes={[plane]} />
    </mesh>
    {/* Motherboard-side and GPU-side PCIe x16 edge connector bars */}
    <mesh position={[riserCenter[0], riserY + 0.003, riserCenter[2]]}>
      <boxGeometry args={[riserLength, 0.006, riserHeight]} />
      <meshStandardMaterial color="#b28cff" metalness={0.62} roughness={0.3} clippingPlanes={[plane]} />
    </mesh>
    <mesh position={[riserCenter[0], riserY + riserDepth - 0.003, riserCenter[2]]}>
      <boxGeometry args={[riserLength, 0.006, riserHeight]} />
      <meshStandardMaterial color="#b28cff" metalness={0.62} roughness={0.3} clippingPlanes={[plane]} />
    </mesh>
  </group>
}

function ChassisModel({ length, width, height, plane }: { length: number; width: number; height: number; plane: THREE.Plane }) {
  const frame = '#6f879f'
  const panel = '#233546'
  const rail = 0.004
  return <group>
    <mesh position={[length / 2, width / 2, height / 2]}><boxGeometry args={[length, width, height]} /><meshBasicMaterial color="#53b6ff" wireframe transparent opacity={0.16} /></mesh>
    <ChassisBar position={[length / 2, 0, height / 2]} size={[length, rail, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length / 2, width, height / 2]} size={[length, rail, rail]} color={frame} plane={plane} />
    <ChassisBar position={[0, width / 2, height / 2]} size={[rail, width, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length, width / 2, height / 2]} size={[rail, width, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length / 2, 0, 0]} size={[length, rail, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length / 2, width, 0]} size={[length, rail, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length / 2, 0, height]} size={[length, rail, rail]} color={frame} plane={plane} />
    <ChassisBar position={[length / 2, width, height]} size={[length, rail, rail]} color={frame} plane={plane} />
    <mesh position={[length / 2, rail / 2, height / 2]}><boxGeometry args={[length - .014, .002, height - .014]} /><meshStandardMaterial color={panel} transparent opacity={0.28} metalness={0.65} roughness={0.32} clippingPlanes={[plane]} /></mesh>
    <mesh position={[length / 2, width - rail / 2, height / 2]}><boxGeometry args={[length - .014, .002, height - .014]} /><meshStandardMaterial color={panel} transparent opacity={0.18} metalness={0.65} roughness={0.32} clippingPlanes={[plane]} /></mesh>
    <mesh position={[length * .49, width / 2, height / 2]}><boxGeometry args={[.0025, width - .012, height - .028]} /><meshStandardMaterial color="#829bb2" transparent opacity={0.48} metalness={0.6} roughness={0.28} clippingPlanes={[plane]} /></mesh>
    <Text position={[length * .49, width / 2 + .004, height * .72]} rotation={[Math.PI / 2, 0, Math.PI / 2]} fontSize={.009} color="#9bb7cf">A4 MIDPLANE</Text>
    {[.08, .92].map((x, index) => <mesh key={index} position={[length * x, width / 2, -.008]}><cylinderGeometry args={[.012, .012, .006, 20]} /><meshStandardMaterial color="#101820" metalness={0.7} roughness={0.3} clippingPlanes={[plane]} /></mesh>)}
  </group>
}

function ChassisBar({ position, size, color, plane }: { position: Vec3; size: Vec3; color: string; plane: THREE.Plane }) { return <mesh position={position}><boxGeometry args={size} /><meshStandardMaterial color={color} metalness={0.72} roughness={0.25} clippingPlanes={[plane]} /></mesh> }

function CpuCooler({ origin, plane, watts }: { origin: Vec3; plane: THREE.Plane; watts: number }) {
  const base = [origin[0] + .0375, origin[1] + .0375, origin[2] + .003] as Vec3
  return <group>
    <mesh position={base}><boxGeometry args={[.073, .073, .006]} /><meshStandardMaterial color="#b9c6d0" metalness={0.8} roughness={0.22} clippingPlanes={[plane]} /></mesh>
    {Array.from({ length: 11 }, (_, index) => <mesh key={index} position={[origin[0] + .008 + index * .006, origin[1] + .0375, origin[2] + .028]}><boxGeometry args={[.003, .068, .043]} /><meshStandardMaterial color="#778999" metalness={0.65} roughness={0.32} clippingPlanes={[plane]} /></mesh>)}
    <mesh position={[origin[0] + .0375, origin[1] + .0375, origin[2] + .054]}><boxGeometry args={[.06, .06, .008]} /><meshStandardMaterial color="#202b35" metalness={0.5} roughness={0.4} clippingPlanes={[plane]} /></mesh>
    <FanAssembly position={[origin[0] + .0375, origin[1] + .0375, origin[2] + .06]} radius={.028} color="#35b8e8" plane={plane} blades={7} />
    <Text position={[origin[0] + .0375, origin[1] + .0375, origin[2] + .071]} fontSize={.008} color="#d4f6ff">CPU {watts}W</Text>
  </group>
}

function GpuModel({ origin, size, plane, label }: { origin: Vec3; size: Vec3; plane: THREE.Plane; label: string }) {
  const [length, width, height] = size
  const base = [origin[0] + length / 2, origin[1] + width / 2, origin[2] + height / 2] as Vec3
  return <group>
    <mesh position={base}><boxGeometry args={[length, width, height]} /><meshStandardMaterial color="#252b36" metalness={0.55} roughness={0.35} clippingPlanes={[plane]} /></mesh>
    <mesh position={[base[0], base[1], origin[2] + height + .003]}><boxGeometry args={[length - .008, width - .008, .006]} /><meshStandardMaterial color="#4b5563" metalness={0.4} roughness={0.3} clippingPlanes={[plane]} /></mesh>
    {Array.from({ length: 18 }, (_, index) => <mesh key={index} position={[origin[0] + .012 + index * ((length - .024) / 18), origin[1] + width / 2, origin[2] + height * .45]}><boxGeometry args={[.0018, width - .02, height * .48]} /><meshStandardMaterial color="#8e9aa7" metalness={0.72} roughness={0.28} clippingPlanes={[plane]} /></mesh>)}
    {[.28, .72].map((fraction, index) => <FanAssembly key={index} position={[origin[0] + length * fraction, origin[1] + width / 2, origin[2] + height + .009]} radius={Math.min(width * .34, .036)} color="#a77bff" plane={plane} blades={7} />)}
    <mesh position={[origin[0] + .003, origin[1] + width / 2, origin[2] + height / 2]}><boxGeometry args={[.006, width - .008, height - .01]} /><meshStandardMaterial color="#b5c1cc" metalness={0.78} roughness={0.24} clippingPlanes={[plane]} /></mesh>
    <Text position={[base[0], origin[1] + width + .004, origin[2] + height + .02]} rotation={[Math.PI / 2, 0, 0]} fontSize={.008} color="#e3d6ff">{label}</Text>
  </group>
}

function PsuModel({ origin, size, plane, label }: { origin: Vec3; size: Vec3; plane: THREE.Plane; label: string }) {
  const [length, width, height] = size
  const base = [origin[0] + length / 2, origin[1] + width / 2, origin[2] + height / 2] as Vec3
  return <group>
    <mesh position={base}><boxGeometry args={size} /><meshStandardMaterial color="#303943" metalness={0.65} roughness={0.35} clippingPlanes={[plane]} /></mesh>
    <mesh position={[base[0], origin[1] + .002, base[2]]}><boxGeometry args={[length - .01, .003, height - .01]} /><meshStandardMaterial color="#111820" metalness={0.5} roughness={0.3} clippingPlanes={[plane]} /></mesh>
    <FanAssembly position={[origin[0] + length * .52, origin[1] - .003, origin[2] + height * .52]} radius={Math.min(height * .32, .019)} color="#f39b54" plane={plane} blades={7} vertical />
    <mesh position={[origin[0] + length + .003, base[1], base[2]]}><boxGeometry args={[.004, width * .7, height * .42]} /><meshStandardMaterial color="#141b22" metalness={0.4} roughness={0.45} clippingPlanes={[plane]} /></mesh>
    <Text position={[base[0], origin[1] + width + .004, base[2]]} rotation={[Math.PI / 2, 0, 0]} fontSize={.008} color="#dbe5ee">{label}</Text>
  </group>
}

function PanelFans({ length, width, height, plane }: { length: number; width: number; height: number; plane: THREE.Plane }) {
  const topFanSize = Math.min(.12, width - .01, (length - .02) / 2)
  const topX0 = Math.max(.005, (length - 2 * topFanSize - .01) / 2)
  const bottomFanSize = Math.min(.092, width - .01, length - .02)
  const positions: Vec3[] = [
    [topX0 + topFanSize / 2, width / 2, height - .0085],
    [topX0 + topFanSize + .01 + topFanSize / 2, width / 2, height - .0085],
    [length / 2, width / 2, .009],
  ]
  return <>{positions.map((position, index) => {
    const size = index < 2 ? topFanSize : bottomFanSize
    const url = index < 2 ? '/models/noctua-nf-a12x15.glb' : '/models/noctua-nf-a9x14.glb'
    const targetThickness = index < 2 ? .015 : .014
    return <GltfAsset key={index} url={url} position={position} fitSize={[size, size, targetThickness]} rotation={[Math.PI / 2, 0, 0]} uniformScale plane={plane} />
  })}</>
}

function RearInterface({ config, length, plane }: { config: SimulationRequest; length: number; plane: THREE.Plane }) {
  const gpu = config.hardware.gpu_position_mm
  const psu = config.hardware.psu_position_mm
  const rear = length + 0.0018
  const dark = { color: '#070d13', metalness: 0.72, roughness: 0.28, clippingPlanes: [plane] }
  const metal = { color: '#8798a6', metalness: 0.82, roughness: 0.24, clippingPlanes: [plane] }
  const gpuDepth = config.hardware.gpu_height_mm / 1000
  const gpuHeight = config.hardware.gpu_width_mm / 1000
  const gpuY = (gpu.y / 1000) + gpuDepth / 2
  const gpuZ = (gpu.z / 1000) + gpuHeight / 2
  const psuDepth = config.hardware.psu_height_mm / 1000
  const psuHeight = config.hardware.psu_width_mm / 1000
  const psuY = (psu.y / 1000) + psuDepth / 2
  const psuZ = (psu.z / 1000) + psuHeight / 2
  return <group>
    {/* Motherboard rear I/O shield and its five stacked connector openings. */}
    <mesh position={[rear, 0.009, 0.103]}><boxGeometry args={[0.003, 0.004, 0.17]} /><meshStandardMaterial {...dark} /></mesh>
    {[0.043, 0.071, 0.099, 0.127, 0.155].map((z, index) => <mesh key={`mb-io-${index}`} position={[rear + 0.001, 0.009, z]}><boxGeometry args={[0.002, 0.006, 0.015]} /><meshStandardMaterial {...metal} /></mesh>)}
    {/* Two-slot GPU I/O bracket. Its rear edge is co-planar with the case
        panel, so the card can actually seat against the expansion slots. */}
    <mesh position={[rear, gpuY, gpuZ]}><boxGeometry args={[0.003, gpuDepth * 0.96, gpuHeight * 0.96]} /><meshStandardMaterial {...dark} /></mesh>
    {[0.32, 0.52, 0.72].map((fraction, index) => <mesh key={`gpu-slot-${index}`} position={[rear + 0.002, gpuY, (gpu.z / 1000) + gpuHeight * fraction]}><boxGeometry args={[0.002, gpuDepth * 0.68, 0.006]} /><meshStandardMaterial {...metal} /></mesh>)}
    {/* The SFX-L IEC inlet sits in the forward PSU bay, beside the slots. */}
    <mesh position={[rear, psuY, psuZ]}><boxGeometry args={[0.003, Math.min(psuDepth * 0.55, 0.036), Math.min(psuHeight * 0.42, 0.026)]} /><meshStandardMaterial {...dark} /></mesh>
  </group>
}

function FanAssembly({ position, radius, color, plane, blades, vertical = false }: { position: Vec3; radius: number; color: string; plane: THREE.Plane; blades: number; vertical?: boolean }) {
  const bladeGeometry = useMemo(() => {
    const inner = radius * .18
    const outer = radius * .86
    const points = [
      [inner, -.24],
      [outer * .68, .02],
      [outer, .16],
      [outer * .92, .34],
      [inner * 1.05, .08],
    ].map(([r, angle]) => new THREE.Vector2(r * Math.cos(angle), r * Math.sin(angle)))
    const shape = new THREE.Shape(points)
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: .003, bevelEnabled: true, bevelSegments: 2, bevelSize: .00045, bevelThickness: .00035 })
    geometry.translate(0, 0, -.0015)
    return geometry
  }, [radius])
  return <group position={position} rotation={vertical ? [Math.PI / 2, 0, 0] : undefined}>
    <mesh><torusGeometry args={[radius * .9, Math.max(radius * .055, .0018), 10, 40]} /><meshStandardMaterial color="#101820" metalness={0.65} roughness={0.28} clippingPlanes={[plane]} /></mesh>
    {Array.from({ length: 4 }, (_, index) => { const angle = (index / 4) * Math.PI * 2; return <mesh key={`brace-${index}`} position={[Math.cos(angle) * radius * .43, Math.sin(angle) * radius * .43, 0]} rotation={[0, 0, angle]}><boxGeometry args={[radius * .70, Math.max(radius * .045, .0015), .0025]} /><meshStandardMaterial color="#1d2a35" metalness={0.65} roughness={0.28} clippingPlanes={[plane]} /></mesh> })}
    {Array.from({ length: blades }, (_, index) => { const angle = (index / blades) * Math.PI * 2; return <mesh key={index} geometry={bladeGeometry} position={[0, 0, .006]} rotation={[0, 0, angle]}><meshStandardMaterial color={color} metalness={0.5} roughness={0.3} clippingPlanes={[plane]} /></mesh> })}
    <mesh position={[0, 0, .009]}><cylinderGeometry args={[radius * .16, radius * .16, .012, 20]} /><meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.25} clippingPlanes={[plane]} /></mesh>
  </group>
}

function temperatureColor(temp: number, range: number[]) { const t = Math.min(1, Math.max(0, (temp - range[0]) / Math.max(range[1] - range[0], 1))); return new THREE.Color().setHSL((1 - t) * .58, .82, .56) }

