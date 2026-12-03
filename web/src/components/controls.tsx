// Small form controls used by all tabs. Number inputs keep what is being typed
// and commit on Enter or when leaving the field, like the desktop inputs.
import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";

interface NumberProps {
  label?: ReactNode;
  value: number;
  onCommit: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  integer?: boolean;
  disabled?: boolean;
  width?: number;
  title?: string;
  testid?: string;
}

export function NumberInput({ label, value, onCommit, min, max, step = 1, integer = false, disabled, width = 90, title, testid }: NumberProps) {
  const id = useId();
  const [text, setText] = useState(String(value));
  // Whether the text is being typed: typed text waits for Enter or for leaving the
  // field, while the arrows (of the field or of the keyboard) and the wheel apply
  // at once. Not read from the event's inputType, which Firefox also sets for the arrows.
  const typing = useRef(false);
  useEffect(() => setText(String(value)), [value]);
  const commit = (raw: string) => {
    // Leaving a field that was not edited changes nothing, even when it shows more
    // digits than it accepts (a detected width in an integer field)
    if (raw === String(value)) return;
    let parsed = integer ? Math.round(Number(raw)) : Number(raw);
    if (raw.trim() === "" || !Number.isFinite(parsed)) return setText(String(value));
    if (min !== undefined) parsed = Math.max(min, parsed);
    if (max !== undefined) parsed = Math.min(max, parsed);
    setText(String(parsed));
    if (parsed !== value) onCommit(parsed);
  };
  return (
    <span className="field" title={title}>
      <input
        id={id}
        type="number"
        data-testid={testid}
        value={text}
        // With a step other than 1 the arrows count from `min` (1, 101, 201...):
        // the lower bound is then only applied when the value is committed
        min={step === 1 ? min : undefined}
        max={max}
        step={step}
        disabled={disabled}
        style={{ width }}
        onChange={(event) => {
          setText(event.target.value);
          if (!typing.current) commit(event.target.value);
        }}
        onPointerDown={() => (typing.current = false)}
        onBlur={(event) => {
          typing.current = false;
          commit(event.target.value);
        }}
        onKeyDown={(event) => {
          typing.current = event.key !== "ArrowUp" && event.key !== "ArrowDown";
          if (event.key === "Enter") commit((event.target as HTMLInputElement).value);
        }}
      />
      {label !== undefined && <label htmlFor={id}>{label}</label>}
    </span>
  );
}

interface CheckProps {
  label: ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => unknown;
  disabled?: boolean;
  title?: string;
}

/**
 * A tick box that changes at once, before the engine has answered. If the change
 * is refused, it goes back to the value it is given.
 */
export function Checkbox({ label, checked, onChange, disabled, title }: CheckProps) {
  const [local, setLocal] = useState(checked);
  const [pending, setPending] = useState(0);
  useEffect(() => {
    if (pending === 0) setLocal(checked);
  }, [checked, pending]);
  return (
    <label className="check" title={title}>
      <input
        type="checkbox"
        checked={local}
        disabled={disabled}
        onChange={(event) => {
          setLocal(event.target.checked);
          setPending((count) => count + 1);
          void Promise.resolve(onChange(event.target.checked)).finally(() => setPending((count) => count - 1));
        }}
      />
      {label}
    </label>
  );
}

export function Panel({ title, children, className = "", style }: { title?: string; children: ReactNode; className?: string; style?: CSSProperties }) {
  return (
    <section className={`panel ${className}`} style={style}>
      {title && <h3>{title}</h3>}
      {children}
    </section>
  );
}

/** Number for display: `digits` significant digits, "–" when not finite. */
export function format(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  if (value === 0) return "0";
  const magnitude = Math.abs(value);
  if (magnitude >= 1e6 || magnitude < 1e-3) return value.toExponential(Math.max(digits - 1, 0));
  return String(Number(value.toPrecision(digits)));
}
