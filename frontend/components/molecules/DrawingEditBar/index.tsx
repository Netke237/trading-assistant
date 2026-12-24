'use client';

import { Text } from '@/components/primitives';
import type { Drawing } from '@/types/overlays';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';
import { channelExtendsRight } from '@/lib/chart/channel';
import styles from './DrawingEditBar.module.css';

const WIDTH_OPTIONS = [1, 2, 3, 4] as const;

export interface DrawingEditBarProps {
  drawing: Drawing;
  onColorChange: (color: string) => void;
  onWidthChange: (width: number) => void;
  onEditText: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
  onToggleLock?: () => void;
  onExtendRightChange?: (extendRight: boolean) => void;
}

// One browser-wide setting, not a property of the selected drawing.
function FibSwitches() {
  const { fibExtraLevels, fibZoneHighlight, setFibExtraLevels, setFibZoneHighlight } = useDrawingPrefsStore();
  const switches = [
    { label: 'Extra levels (all Fibonacci)', checked: fibExtraLevels, onChange: setFibExtraLevels },
    { label: '50–61.8% zone (all Fibonacci)', checked: fibZoneHighlight, onChange: setFibZoneHighlight },
  ];
  return (
    <>
      {switches.map((s) => (
        <label key={s.label} className={styles.switchLabel}>
          <input type="checkbox" checked={s.checked} onChange={(e) => s.onChange(e.target.checked)} />
          <Text size={11} weight={400} tone="secondary">{s.label}</Text>
        </label>
      ))}
      <div className={styles.divider} aria-hidden="true" />
    </>
  );
}

export default function DrawingEditBar({
  drawing,
  onColorChange,
  onWidthChange,
  onEditText,
  onDuplicate,
  onDelete,
  onToggleLock,
  onExtendRightChange,
}: DrawingEditBarProps) {
  return (
    <div className={styles.bar} role="toolbar" aria-label="Drawing edit bar">
      <label className={styles.colorLabel}>
        <Text size={11} weight={400} tone="secondary">Colour</Text>
        <input
          type="color"
          className={styles.colorInput}
          aria-label="Drawing colour"
          value={drawing.color}
          onChange={(e) => onColorChange(e.target.value)}
        />
      </label>

      <div className={styles.divider} aria-hidden="true" />

      <div className={styles.group}>
        <Text size={11} weight={400} tone="secondary">Width</Text>
        {WIDTH_OPTIONS.map((w) => (
          <button
            key={w}
            type="button"
            className={`${styles.widthBtn} ${drawing.width === w ? styles.widthBtnActive : ''}`}
            aria-label={`Thickness ${w}`}
            aria-pressed={drawing.width === w}
            onClick={() => onWidthChange(w)}
          >
            {w}
          </button>
        ))}
      </div>

      <div className={styles.divider} aria-hidden="true" />

      {drawing.kind === 'fib' && <FibSwitches />}

      {drawing.kind === 'channel' && (
        <>
          <label className={styles.switchLabel}>
            <input
              type="checkbox"
              checked={channelExtendsRight(drawing)}
              onChange={(e) => onExtendRightChange?.(e.target.checked)}
            />
            <Text size={11} weight={400} tone="secondary">Extend right</Text>
          </label>
          <div className={styles.divider} aria-hidden="true" />
        </>
      )}

      {drawing.kind === 'text' && (
        <button type="button" className={styles.actionBtn} onClick={onEditText}>
          Edit
        </button>
      )}
      <button type="button" className={styles.actionBtn} onClick={onToggleLock}>
        {drawing.locked ? 'Unlock' : 'Lock'}
      </button>
      <button type="button" className={styles.actionBtn} onClick={onDuplicate}>
        Duplicate
      </button>
      <button
        type="button"
        className={`${styles.actionBtn} ${styles.deleteBtn}`}
        onClick={onDelete}
        disabled={drawing.locked}
        title={drawing.locked ? 'Unlock to delete' : undefined}
      >
        Delete
      </button>
    </div>
  );
}
