import { Canvas } from '@react-three/fiber'
import { OrbitControls, Line, PerspectiveCamera, Text } from '@react-three/drei'
import * as THREE from 'three'
import type { Result, SimulationRequest } from '../types'

type Props = { config: SimulationRequest; result?: Result; mode: 'layout' | 'cfd'; clip: number }
export function SceneView({ config, result, mode, clip }: Props) {
  return <div className="scene-shell"><Canvas gl={{ antialias: true, localClippingEnabled: true }}><PerspectiveCamera makeDefault position={[0.5, 0.46, 0.52]} fov={42} /><color attach="background" args={['#0a0f17']} /><ambientLight intensity={1.8} /><directionalLight position={[2, 3, 4]} intensity={2.2} /><Scene config={config} result={result} mode={mode} clip={clip} /><OrbitControls makeDefault enableDamping target={[0.16, 0.08, 0.1]} /></Canvas><div className="axis-label"><span className="axis-x">X</span><span className="axis-y">Y</span><span className="axis-z">Z</span></div><div className="scene-hud"><span className="live-dot" /> {mode === 'cfd' ? 'CFD FIELD / STREAMLINES' : 'LAYOUT PREVIEW'} <span className="hud-unit">SI / m</span></div></div>
}
function Scene({ config, result, mode, clip }: Props) {
  const l = config.chassis.length_mm / 1000, w = config.chassis.width_mm / 1000, h = config.chassis.height_mm / 1000
  const plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), -clip * l)
  return <group position={[-l / 2, -w / 2, -h / 2]}>
    <mesh position={[l / 2, w / 2, h / 2]}><boxGeometry args={[l, w, h]} /><meshBasicMaterial color="#53b6ff" wireframe transparent opacity={0.25} /></mesh>
    <HardwareBox position={[l * .26, w * .43, h * .34]} size={[.075, .075, .053]} color="#38bdf8" label="CPU" plane={plane} />
    <HardwareBox position={[l * .68, w * .48, h * .48]} size={[config.hardware.gpu_length_mm / 1000, config.hardware.gpu_width_mm / 1000, config.hardware.gpu_height_mm / 1000]} color="#b77bff" label="GPU" plane={plane} />
    <mesh position={[l * .49, w / 2, h / 2]}><boxGeometry args={[.002, w - .006, h - .028]} /><meshStandardMaterial color="#53687d" transparent opacity={0.22} clippingPlanes={[plane]} /></mesh>
    {[.25, .75].map((x, i) => <group key={i} position={[l * x, w / 2, h - .008]}><mesh rotation={[0, 0, 0]}><cylinderGeometry args={[.053, .053, .012, 32]} /><meshStandardMaterial color="#ff9d57" emissive="#6a2815" emissiveIntensity={0.5} clippingPlanes={[plane]} /></mesh><Line points={[[l * x - .045, w / 2, h], [l * x + .045, w / 2, h]]} color="#ffd6ad" lineWidth={1} /></group>)}
    {mode === 'cfd' && result?.streamlines.lines.map((line, index) => <Line key={index} points={line.map(([x, y, z]) => [x, y, z] as [number, number, number])} color={temperatureColor(line[line.length - 1]?.[3] ?? 30, result.streamlines.temperature_range_c)} lineWidth={0.7} transparent opacity={0.7} />)}
    {mode === 'layout' && <Text position={[l * .26, w * .43, h * .39]} fontSize={.012} color="#b9e9ff">CPU {config.thermal.cpu_watts}W</Text>}
  </group>
}
function HardwareBox({ position, size, color, label, plane }: { position: [number, number, number]; size: [number, number, number]; color: string; label: string; plane: THREE.Plane }) { return <group position={position}><mesh><boxGeometry args={size} /><meshStandardMaterial color={color} roughness={0.55} metalness={0.22} clippingPlanes={[plane]} /></mesh><Text position={[0, 0, size[2] / 2 + .008]} fontSize={.011} color="#f6f9ff">{label}</Text></group> }
function temperatureColor(temp: number, range: number[]) { const t = Math.min(1, Math.max(0, (temp - range[0]) / Math.max(range[1] - range[0], 1))); return new THREE.Color().setHSL((1 - t) * .58, .82, .56) }
