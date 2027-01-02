import { ChevronDown, Fan, Layers3, Thermometer } from 'lucide-react'
import type { SimulationRequest } from '../types'

type Props = { config: SimulationRequest; onChange: (config: SimulationRequest) => void }
const presets: Record<string, Partial<SimulationRequest['chassis']>> = {
  'Shiny Snake S300 Pro (top dual exhaust)': { preset: 'Shiny Snake S300 Pro (top dual exhaust)', length_mm: 310, width_mm: 134, height_mm: 205, side_panel_open_area: 0.42, cpu_duct: true },
  'S300 Pro (open duct comparison)': { preset: 'S300 Pro (open duct comparison)', length_mm: 310, width_mm: 134, height_mm: 205, side_panel_open_area: 0.52, cpu_duct: false },
}

type Panel = 'top_fans' | 'bottom_fans'
export function ControlPanel({ config, onChange }: Props) {
  const setThermal = (key: keyof SimulationRequest['thermal'], value: number) => onChange({ ...config, thermal: { ...config.thermal, [key]: value } })
  const setFan = (panel: Panel, index: number, patch: Partial<SimulationRequest['hardware']['top_fans'][number]>) => onChange({ ...config, hardware: { ...config.hardware, [panel]: config.hardware[panel].map((fan, i) => i === index ? { ...fan, ...patch } : fan) } })
  const setChassis = (patch: Partial<SimulationRequest['chassis']>) => onChange({ ...config, chassis: { ...config.chassis, ...patch } })
  const setPosition = (part: 'cpu_position_mm' | 'gpu_position_mm' | 'psu_position_mm', axis: 'x' | 'y' | 'z', value: number) => onChange({ ...config, hardware: { ...config.hardware, [part]: { ...config.hardware[part], [axis]: value } } })
  return <aside className="control-panel">
    <div className="panel-intro"><span className="eyebrow">MODEL INPUTS</span><p>Parameterize the enclosure and solve a steady-state thermal snapshot.</p></div>
    <Section title="Chassis & airflow" icon={<Layers3 size={15} />}>
      <select className="select" value={config.chassis.preset} onChange={e => setChassis(presets[e.target.value])}><option>{Object.keys(presets)[0]}</option><option>{Object.keys(presets)[1]}</option></select>
      <Range label="Length" value={config.chassis.length_mm} min={220} max={450} step={1} suffix=" mm" onChange={v => setChassis({ length_mm: v })} />
      <Range label="Width" value={config.chassis.width_mm} min={90} max={250} step={1} suffix=" mm" onChange={v => setChassis({ width_mm: v })} />
      <Range label="Height" value={config.chassis.height_mm} min={130} max={320} step={1} suffix=" mm" onChange={v => setChassis({ height_mm: v })} />
      <div className="metric-grid"><Metric label="LENGTH" value={`${config.chassis.length_mm} mm`} /><Metric label="WIDTH" value={`${config.chassis.width_mm} mm`} /><Metric label="HEIGHT" value={`${config.chassis.height_mm} mm`} /></div>
      <label className="switch-row"><span>CPU 6 mm duct</span><input type="checkbox" checked={config.chassis.cpu_duct} onChange={e => setChassis({ cpu_duct: e.target.checked })} /><span className="switch" /></label>
      <Range label="Side panel open area" value={config.chassis.side_panel_open_area * 100} min={0} max={90} step={1} suffix="%" onChange={v => setChassis({ side_panel_open_area: v / 100 })} />
    </Section>
    <Section title="Component layout" icon={<Layers3 size={15} />}>
      <Position title="CPU cooler" value={config.hardware.cpu_position_mm} onChange={(axis, value) => setPosition('cpu_position_mm', axis, value)} max={{ x: 210, y: 79, z: 110 }} />
      <Position title="GPU riser card" value={config.hardware.gpu_position_mm} onChange={(axis, value) => setPosition('gpu_position_mm', axis, value)} max={{ x: 65, y: 82, z: 80 }} />
      <Position title="SFX PSU" value={config.hardware.psu_position_mm} onChange={(axis, value) => setPosition('psu_position_mm', axis, value)} max={{ x: 180, y: 69, z: 105 }} />
    </Section>
    <Section title="Thermal loads" icon={<Thermometer size={15} />}>
      <Range label="CPU package" value={config.thermal.cpu_watts} min={45} max={120} step={1} suffix="W" onChange={v => setThermal('cpu_watts', v)} hot />
      <Range label="GPU board" value={config.thermal.gpu_watts} min={150} max={320} step={1} suffix="W" onChange={v => setThermal('gpu_watts', v)} hot />
      <Range label="SFX PSU" value={config.thermal.psu_watts} min={0} max={150} step={1} suffix="W" onChange={v => setThermal('psu_watts', v)} hot />
      <Range label="Ambient" value={config.thermal.ambient_c} min={0} max={45} step={1} suffix="°C" onChange={v => setThermal('ambient_c', v)} />
    </Section>
    <Section title="Fan controls" icon={<Fan size={15} />}>
      <FanBank title="Top exhaust / intake" panel="top_fans" fans={config.hardware.top_fans} setFan={setFan} />
      <FanBank title="Bottom Noctua NF-A9x14 (92 mm)" panel="bottom_fans" fans={config.hardware.bottom_fans} setFan={setFan} />
      <Range label="CPU fan speed" value={config.hardware.cpu_fan_rpm} min={800} max={3000} step={50} suffix="RPM" onChange={v => onChange({ ...config, hardware: { ...config.hardware, cpu_fan_rpm: v } })} />
    </Section>
  </aside>
}

function FanBank({ title, panel, fans, setFan }: { title: string; panel: Panel; fans: SimulationRequest['hardware']['top_fans']; setFan: (panel: Panel, index: number, patch: Partial<SimulationRequest['hardware']['top_fans'][number]>) => void }) { return <div className="fan-bank"><div className="fan-title"><span>{title}</span><b>{fans.reduce((sum, fan) => sum + fan.rpm, 0)} RPM</b></div>{fans.map((fan, index) => <div className="fan-control" key={index}><div className="fan-title"><span>FAN {index + 1}</span><b>{fan.rpm} RPM</b></div><Range label="Speed" value={fan.rpm} min={800} max={2200} step={50} suffix="" onChange={v => setFan(panel, index, { rpm: v })} /><div className="segmented"><button className={fan.direction === 'exhaust' ? 'active' : ''} onClick={() => setFan(panel, index, { direction: 'exhaust' })}>EXHAUST</button><button className={fan.direction === 'intake' ? 'active' : ''} onClick={() => setFan(panel, index, { direction: 'intake' })}>INTAKE</button></div></div>)}</div> }
function Position({ title, value, max, onChange }: { title: string; value: { x: number; y: number; z: number }; max: { x: number; y: number; z: number }; onChange: (axis: 'x' | 'y' | 'z', value: number) => void }) { return <div className="position-control"><div className="fan-title"><span>{title} ORIGIN</span><b>{value.x}/{value.y}/{value.z} mm</b></div><Range label="X" value={value.x} min={0} max={max.x} step={1} suffix="" onChange={v => onChange('x', v)} /><Range label="Y" value={value.y} min={0} max={max.y} step={1} suffix="" onChange={v => onChange('y', v)} /><Range label="Z" value={value.z} min={0} max={max.z} step={1} suffix="" onChange={v => onChange('z', v)} /></div> }
function Section({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) { return <details className="accordion" open><summary><span className="summary-icon">{icon}</span>{title}<ChevronDown size={15} className="chevron" /></summary><div className="accordion-body">{children}</div></details> }
function Metric({ label, value }: { label: string; value: string }) { return <div className="metric"><span>{label}</span><strong>{value}</strong></div> }
function Range({ label, value, min, max, step, suffix, onChange, hot }: { label: string; value: number; min: number; max: number; step: number; suffix: string; onChange: (value: number) => void; hot?: boolean }) { return <label className="range-wrap"><span className="range-label"><span>{label}</span><b className={hot ? 'hot-text' : ''}>{value}{suffix}</b></span><input type="range" min={min} max={max} step={step} value={value} onChange={e => onChange(Number(e.target.value))} /></label> }
