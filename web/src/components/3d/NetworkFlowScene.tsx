"use client";

import { OrbitControls, Line } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useRef } from "react";
import type { Group } from "three";

interface SceneProps {
  tenantCode: string;
  alertCount: number;
  holdCount: number;
  paymentCount: number;
}

function NetworkNodes({ alertCount, holdCount, paymentCount }: Omit<SceneProps, "tenantCode">) {
  const groupRef = useRef<Group>(null);
  useFrame((_state, delta) => {
    if (groupRef.current) {
      groupRef.current.rotation.y += delta * 0.15;
    }
  });

  const nodes: Array<{ pos: [number, number, number]; color: string; size: number }> = [
    { pos: [0, 0.2, 0], color: "#14b8a6", size: 0.36 },
    { pos: [-2.1, 0.4, 0.6], color: alertCount > 0 ? "#ea580c" : "#0284c7", size: 0.24 },
    { pos: [2.1, -0.3, 0.4], color: holdCount > 0 ? "#dc2626" : "#0284c7", size: 0.24 },
    { pos: [0.2, 1.3, -1.5], color: paymentCount > 0 ? "#0284c7" : "#64748b", size: 0.22 },
    { pos: [-1.2, -1.1, -1.2], color: "#0f766e", size: 0.2 },
    { pos: [1.4, 1.0, 1.4], color: "#0f766e", size: 0.2 },
  ];

  const edges: Array<[[number, number, number], [number, number, number]]> = [
    [nodes[0]!.pos, nodes[1]!.pos],
    [nodes[0]!.pos, nodes[2]!.pos],
    [nodes[0]!.pos, nodes[3]!.pos],
    [nodes[1]!.pos, nodes[4]!.pos],
    [nodes[2]!.pos, nodes[5]!.pos],
  ];

  return (
    <group ref={groupRef}>
      {edges.map(([start, end], i) => (
        <Line key={i} points={[start, end]} color="#38bdf8" lineWidth={1.2} transparent opacity={0.55} />
      ))}
      {nodes.map((n, idx) => (
        <mesh key={idx} position={n.pos}>
          <sphereGeometry args={[n.size, 24, 24]} />
          <meshStandardMaterial color={n.color} roughness={0.35} metalness={0.2} />
        </mesh>
      ))}
    </group>
  );
}

export default function NetworkFlowScene(props: SceneProps) {
  return (
    <div className="relative h-64 w-full overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
      <Canvas camera={{ position: [0, 0.6, 5.2], fov: 45 }}>
        <ambientLight intensity={0.75} />
        <pointLight position={[5, 5, 5]} intensity={1.2} />
        <NetworkNodes alertCount={props.alertCount} holdCount={props.holdCount} paymentCount={props.paymentCount} />
        <OrbitControls enableZoom={false} enablePan={false} />
      </Canvas>
      <div className="pointer-events-none absolute bottom-2 left-3 rounded bg-slate-900/80 px-2.5 py-1 text-[11px] text-slate-200">
        Synthetic Topology Preview ({props.tenantCode}) — Alerts: {props.alertCount}, Holds: {props.holdCount},
        Payments: {props.paymentCount}
      </div>
    </div>
  );
}
