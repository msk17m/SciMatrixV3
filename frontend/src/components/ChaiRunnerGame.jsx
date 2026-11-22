import React, { useEffect, useRef, useState } from "react";

export default function ChaiRunnerGame() {
  const canvasRef = useRef(null);
  const [highScore, setHighScore] = useState(() => {
    return parseInt(localStorage.getItem("chai_runner_hi") || "0", 10);
  });
  const [gameOver, setGameOver] = useState(false);

  const stateRef = useRef({
    running: true,
    speed: 4.4,
    frame: 0,
    score: 0,
    chai: 0,
    dino: { x: 52, y: 94, vy: 0, w: 26, h: 28, jumps: 0, grounded: true },
    obstacles: [],
    bonuses: [],
    clouds: [
      { x: 140, y: 24, speed: 0.45 },
      { x: 380, y: 38, speed: 0.32 },
      { x: 610, y: 18, speed: 0.55 },
    ],
  });

  const triggerJump = () => {
    const st = stateRef.current;
    if (!st.running) {
      st.running = true;
      st.speed = 4.4;
      st.frame = 0;
      st.score = 0;
      st.chai = 0;
      st.dino = { x: 52, y: 94, vy: 0, w: 26, h: 28, jumps: 0, grounded: true };
      st.obstacles = [];
      st.bonuses = [];
      setGameOver(false);
      return;
    }
    if (st.dino.jumps < 2) {
      st.dino.vy = -8.6;
      st.dino.grounded = false;
      st.dino.jumps += 1;
    }
  };

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.code === "Space" || e.code === "ArrowUp") {
        const tag = (e.target && e.target.tagName) || "";
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
        e.preventDefault();
        triggerJump();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    let animId;

    const OBSTACLE_LABELS = ["Reviewer #2", "Paywall", "p > 0.05", "404 Ref"];

    const renderLoop = () => {
      const st = stateRef.current;
      const W = canvas.width;
      const H = canvas.height;
      const GROUND_Y = 122;

      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, W, H);

      ctx.fillStyle = "#f1f5f9";
      st.clouds.forEach((c) => {
        if (st.running) c.x -= c.speed;
        if (c.x < -60) c.x = W + 40;
        ctx.beginPath();
        ctx.roundRect(c.x, c.y, 46, 12, 6);
        ctx.fill();
      });

      ctx.strokeStyle = "#cbd5e1";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, GROUND_Y);
      ctx.lineTo(W, GROUND_Y);
      ctx.stroke();

      ctx.fillStyle = "#e2e8f0";
      for (let gx = -(st.frame * st.speed) % 36; gx < W; gx += 36) {
        ctx.fillRect(gx, GROUND_Y + 5, 12, 2);
      }

      if (st.running) {
        st.frame += 1;
        st.speed = Math.min(8.5, 4.4 + st.frame * 0.0008);

        st.dino.vy += 0.45;
        st.dino.y += st.dino.vy;
        if (st.dino.y >= GROUND_Y - st.dino.h) {
          st.dino.y = GROUND_Y - st.dino.h;
          st.dino.vy = 0;
          st.dino.grounded = true;
          st.dino.jumps = 0;
        }

        if (st.frame % Math.max(58, Math.floor(105 - st.speed * 5)) === 0) {
          const label = OBSTACLE_LABELS[Math.floor(Math.random() * OBSTACLE_LABELS.length)];
          const h = 20 + Math.floor(Math.random() * 12);
          st.obstacles.push({ x: W + 20, y: GROUND_Y - h, w: 20, h, label });
        }

        if (st.frame % 135 === 0) {
          st.bonuses.push({
            x: W + 20,
            y: GROUND_Y - 56 - Math.floor(Math.random() * 22),
            w: 18,
            h: 18,
            collected: false,
          });
        }

        for (let i = st.obstacles.length - 1; i >= 0; i--) {
          const ob = st.obstacles[i];
          ob.x -= st.speed;
          if (
            st.dino.x + st.dino.w - 6 > ob.x &&
            st.dino.x + 6 < ob.x + ob.w &&
            st.dino.y + st.dino.h - 4 > ob.y
          ) {
            st.running = false;
            setGameOver(true);
            const finalScore = Math.floor(st.score);
            setHighScore((prev) => {
              const nextHi = Math.max(prev, finalScore);
              localStorage.setItem("chai_runner_hi", String(nextHi));
              return nextHi;
            });
          }
          if (ob.x < -60) st.obstacles.splice(i, 1);
        }

        for (let i = st.bonuses.length - 1; i >= 0; i--) {
          const b = st.bonuses[i];
          b.x -= st.speed;
          if (
            !b.collected &&
            st.dino.x + st.dino.w > b.x &&
            st.dino.x < b.x + b.w &&
            st.dino.y + st.dino.h > b.y &&
            st.dino.y < b.y + b.h
          ) {
            b.collected = true;
            st.score += 25;
            st.chai += 1;
          }
          if (b.x < -30 || b.collected) st.bonuses.splice(i, 1);
        }

        st.score += 0.15;
      }

      const d = st.dino;
      ctx.save();
      ctx.fillStyle = "#0f172a";
      ctx.beginPath();
      ctx.roundRect(d.x, d.y + 6, d.w - 4, d.h - 10, 4);
      ctx.fill();
      ctx.fillRect(d.x + 7, d.y, 17, 12);
      ctx.fillStyle = "#ea580c";
      ctx.fillRect(d.x + 4, d.y - 3, 23, 3);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(d.x + 19, d.y + 3, 3, 3);
      ctx.fillStyle = "#334155";
      const legOffset = st.running && d.grounded ? (Math.floor(st.frame / 5) % 2 === 0 ? 3 : -3) : 0;
      ctx.fillRect(d.x + 4, d.y + d.h - 5, 4, 5 + (legOffset > 0 ? 2 : 0));
      ctx.fillRect(d.x + 13, d.y + d.h - 5, 4, 5 + (legOffset < 0 ? 2 : 0));
      ctx.restore();

      st.obstacles.forEach((ob) => {
        ctx.fillStyle = "#dc2626";
        ctx.beginPath();
        ctx.roundRect(ob.x, ob.y, ob.w, ob.h, 4);
        ctx.fill();
        ctx.fillStyle = "#64748b";
        ctx.font = "600 9px 'JetBrains Mono', monospace";
        ctx.fillText(ob.label, ob.x - 10, ob.y - 5);
      });

      st.bonuses.forEach((b) => {
        ctx.font = "15px sans-serif";
        ctx.fillText("☕", b.x, b.y + 14);
      });

      ctx.fillStyle = "#475569";
      ctx.font = "600 11px 'JetBrains Mono', monospace";
      const hiStr = String(Math.max(highScore, Math.floor(st.score))).padStart(5, "0");
      const curStr = String(Math.floor(st.score)).padStart(5, "0");
      ctx.fillText(`HI ${hiStr}   ${curStr}   Chai x${st.chai}`, W - 220, 20);

      if (!st.running) {
        ctx.fillStyle = "rgba(255, 255, 255, 0.88)";
        ctx.fillRect(0, 0, W, H);
        ctx.fillStyle = "#0f172a";
        ctx.font = "700 13px 'Space Grotesk', sans-serif";
        ctx.fillText("PEER REVIEW COLLISION! (GAME OVER)", W / 2 - 120, H / 2 - 6);
        ctx.fillStyle = "#ea580c";
        ctx.font = "600 11.5px 'DM Sans', sans-serif";
        ctx.fillText("Press SPACE or Click Canvas to Jump Back In", W / 2 - 118, H / 2 + 14);
      }

      animId = requestAnimationFrame(renderLoop);
    };

    animId = requestAnimationFrame(renderLoop);
    return () => cancelAnimationFrame(animId);
  }, [highScore]);

  return (
    <div className="dino-game-wrapper">
      <div className="dino-game-header">
        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          <strong style={{ fontFamily: "var(--font-heading)", color: "var(--text-main)" }}>
            Chai &amp; Citations Runner
          </strong>
          <span style={{ color: "var(--text-muted)", fontSize: "0.73rem" }}>
            Jump over &ldquo;Reviewer #2&rdquo; while your papers process in the background
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <span className="trim-badge">SPACE / Up / Click</span>
          {gameOver && (
            <button type="button" className="btn-secondary" style={{ padding: "3px 9px" }} onClick={triggerJump}>
              Replay
            </button>
          )}
        </div>
      </div>
      <canvas
        ref={canvasRef}
        width={720}
        height={140}
        className="dino-canvas"
        onClick={triggerJump}
        title="Click or press SPACE to jump"
      />
    </div>
  );
}

