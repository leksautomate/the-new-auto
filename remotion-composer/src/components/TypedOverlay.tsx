import {
  AbsoluteFill,
  interpolate,
  Easing,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface TypedOverlayProps {
  // Top line: the place / battle name (e.g. "THE SOMME")
  location: string;
  // Bottom line: the figure / date that types out (e.g. "1 JULY 1916 · 57,000 BRITISH CASUALTIES")
  detail: string;
  accent?: string; // accent bar + cursor color
  fadeInSeconds?: number;
  holdSeconds?: number;
  fadeOutSeconds?: number;
  typeSpeedCps?: number; // characters per second for the typewriter
  overlay?: boolean; // transparent background for compositing
}

/**
 * TypedOverlay — a documentary lower-third. A left accent bar grows in,
 * the location label appears, and the detail line (troop numbers, dates,
 * casualties) types out character by character with a blinking cursor.
 * Rendered transparent (overlay) and composited over footage in post.
 */
export const TypedOverlay: React.FC<TypedOverlayProps> = ({
  location,
  detail,
  accent = "#E6C067",
  fadeInSeconds = 0.5,
  holdSeconds = 4.0,
  fadeOutSeconds = 0.6,
  typeSpeedCps = 22,
  overlay = true,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fadeInF = Math.round(fadeInSeconds * fps);
  const holdF = Math.round(holdSeconds * fps);
  const fadeOutF = Math.round(fadeOutSeconds * fps);
  const fadeOutStart = fadeInF + holdF;
  const fadeOutEnd = fadeOutStart + fadeOutF;

  const opacity = interpolate(
    frame,
    [0, fadeInF, fadeOutStart, fadeOutEnd],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.ease) }
  );

  // Accent bar grows in height during fade-in
  const barH = interpolate(frame, [0, fadeInF + Math.round(0.2 * fps)], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  // Typewriter: location types first, then detail
  const cps = typeSpeedCps;
  const typeStart = fadeInF;
  const charsLoc = Math.max(
    0,
    Math.min(location.length, Math.floor(((frame - typeStart) * cps) / fps))
  );
  const locDoneFrame = typeStart + Math.ceil((location.length / cps) * fps) + Math.round(0.25 * fps);
  const charsDet = Math.max(
    0,
    Math.min(detail.length, Math.floor(((frame - locDoneFrame) * cps) / fps))
  );

  const locTyping = charsLoc < location.length;
  const detTyping = !locTyping && charsDet < detail.length;
  const cursorOn = Math.floor(frame / Math.round(0.4 * fps)) % 2 === 0;

  const shownLoc = location.slice(0, charsLoc);
  const shownDet = detail.slice(0, charsDet);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: overlay ? "transparent" : "#000",
        justifyContent: "flex-end",
        alignItems: "flex-start",
      }}
    >
      <div
        style={{
          opacity,
          display: "flex",
          flexDirection: "row",
          alignItems: "stretch",
          marginLeft: 130,
          marginBottom: 140,
          maxWidth: "78%",
        }}
      >
        {/* Left accent bar */}
        <div
          style={{
            width: 8,
            alignSelf: "stretch",
            background: accent,
            borderRadius: 4,
            marginRight: 28,
            transform: `scaleY(${barH / 100})`,
            transformOrigin: "top",
            boxShadow: `0 0 18px 0 ${accent}66`,
          }}
        />
        <div style={{ display: "flex", flexDirection: "column", justifyContent: "flex-end" }}>
          {/* Location line */}
          <div
            style={{
              fontFamily: "'Space Grotesk','Inter','Helvetica Neue',system-ui,sans-serif",
              fontWeight: 800,
              fontSize: 66,
              letterSpacing: "0.06em",
              color: "#FFFFFF",
              textTransform: "uppercase",
              lineHeight: 1.05,
              textShadow: "0 2px 14px rgba(0,0,0,0.95), 0 1px 3px rgba(0,0,0,0.85)",
            }}
          >
            {shownLoc}
            {locTyping && (
              <span style={{ opacity: cursorOn ? 1 : 0, color: accent }}>▋</span>
            )}
          </div>
          {/* Detail line (typed) */}
          <div
            style={{
              marginTop: 16,
              fontFamily: "'JetBrains Mono','Consolas','Courier New',monospace",
              fontWeight: 600,
              fontSize: 40,
              letterSpacing: "0.02em",
              color: accent,
              lineHeight: 1.2,
              textShadow: "0 2px 12px rgba(0,0,0,0.95), 0 1px 3px rgba(0,0,0,0.85)",
            }}
          >
            {shownDet}
            {(detTyping || (!locTyping && charsDet >= detail.length)) && (
              <span style={{ opacity: cursorOn ? 1 : 0 }}>▋</span>
            )}
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
