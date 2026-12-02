"use client";

import { useEffect, useRef } from "react";
import {
  DjangoIcon,
  FastAPIIcon,
  FlaskIcon,
  LiteStarIcon,
  MongoDBIcon,
  PrismaIcon,
  SQLAlchemyIcon,
  SQLModelIcon,
} from "@/components/logo-icons";

type IconEntry = {
  id: number;
  Icon: React.ComponentType<{ className?: string }>;
  x: number; // vw % (layout position)
  y: number; // px from top (layout position)
  size: number; // px
  speed: number; // scroll parallax factor
  opacity: number;
  rotate: number; // base rotation deg
  // Oscillator params
  freqX: number; // rad/s horizontal drift
  freqY: number; // rad/s vertical bob
  freqR: number; // rad/s rotation wobble
  ampX: number; // px horizontal travel
  ampY: number; // px vertical travel
  ampR: number; // deg rotation travel
  phaseX: number; // starting phase (rad)
  phaseY: number;
  phaseR: number;
};

const ICON_POOL = [
  FastAPIIcon,
  DjangoIcon,
  FlaskIcon,
  LiteStarIcon,
  SQLAlchemyIcon,
  SQLModelIcon,
  MongoDBIcon,
  PrismaIcon,
];

const TAU = Math.PI * 2;

function seededRng(seed: number) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) & 0xffffffff;
    return (s >>> 0) / 0xffffffff;
  };
}

function buildIcons(count: number): IconEntry[] {
  const rng = seededRng(37);

  // Balanced, shuffled icon list — each type appears ~equally.
  const iconList = Array.from(
    { length: count },
    (_, i) => ICON_POOL[i % ICON_POOL.length],
  );
  for (let i = iconList.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [iconList[i], iconList[j]] = [iconList[j], iconList[i]];
  }

  // Rejection-sample positions so same type stays spread out.
  const placed: { Icon: (typeof ICON_POOL)[number]; x: number; y: number }[] =
    [];
  const positions = iconList.map((Icon) => {
    let x = rng() * 100;
    let y = 10 + rng() * 560;
    for (let attempt = 0; attempt < 20; attempt++) {
      const clash = placed.some(
        (e) =>
          e.Icon === Icon && Math.abs(e.x - x) < 30 && Math.abs(e.y - y) < 200,
      );
      if (!clash) break;
      x = rng() * 100;
      y = 10 + rng() * 560;
    }
    placed.push({ Icon, x, y });
    return { x, y };
  });

  return iconList.map((Icon, i) => ({
    id: i,
    Icon,
    x: positions[i].x,
    y: positions[i].y,
    size: 18 + Math.floor(rng() * 50), // 18–68 px
    speed: 0.04 + rng() * 0.44,
    opacity: 0.05 + rng() * 0.17,
    rotate: Math.floor(rng() * 80 - 40),
    freqX: 0.08 + rng() * 0.22, // 0.08–0.30 rad/s
    freqY: 0.12 + rng() * 0.28, // 0.12–0.40 rad/s
    freqR: 0.04 + rng() * 0.14, // 0.04–0.18 rad/s
    ampX: 4 + rng() * 14, // 4–18 px
    ampY: 6 + rng() * 16, // 6–22 px
    ampR: 1.5 + rng() * 7, // 1.5–8.5 deg
    phaseX: rng() * TAU,
    phaseY: rng() * TAU,
    phaseR: rng() * TAU,
  }));
}

const ICONS = buildIcons(28);

export function FloatingIcons() {
  const iconRefs = useRef<(HTMLDivElement | null)[]>([]);
  const scrollYRef = useRef(0);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    const onScroll = () => {
      scrollYRef.current = window.scrollY;
    };
    window.addEventListener("scroll", onScroll, { passive: true });

    const start = performance.now();
    const tick = (now: number) => {
      const t = (now - start) / 1000;
      const sy = scrollYRef.current;

      ICONS.forEach((entry, idx) => {
        const el = iconRefs.current[idx];
        if (!el) return;
        const fx = entry.ampX * Math.sin(entry.freqX * t + entry.phaseX);
        const fy = entry.ampY * Math.sin(entry.freqY * t + entry.phaseY);
        const fr = entry.ampR * Math.sin(entry.freqR * t + entry.phaseR);
        // Parallax
        const scrollShift = sy * entry.speed;
        el.style.transform = `translate(${fx}px, ${fy + scrollShift}px) rotate(${entry.rotate + fr}deg)`;
      });

      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);

    return () => {
      window.removeEventListener("scroll", onScroll);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  return (
    <div
      aria-hidden
      className="pointer-events-none absolute inset-0 overflow-hidden"
    >
      {ICONS.map((entry, idx) => (
        <div
          key={entry.id}
          ref={(el) => {
            iconRefs.current[idx] = el;
          }}
          className="absolute"
          style={{
            left: `${entry.x}vw`,
            top: `${entry.y}px`,
            width: entry.size,
            height: entry.size,
            opacity: entry.opacity,
            willChange: "transform",
          }}
        >
          <entry.Icon className="w-full h-full text-white" />
        </div>
      ))}
    </div>
  );
}
