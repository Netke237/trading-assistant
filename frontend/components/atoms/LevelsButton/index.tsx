'use client';
/**
 * The "Levels" button on the /chart top bar (CHART-LEVELS-ATR T4), next to
 * Structure. Opens the Levels panel. Disabled until the levels store is
 * hydrated (D15). `title` carries the hidden-zone note (D4).
 */
import styles from './LevelsButton.module.css';

interface Props {
  onClick: () => void;
  disabled: boolean;
  active: boolean;
  title: string;
}

export default function LevelsButton({ onClick, disabled, active, title }: Props) {
  return (
    <button
      type="button"
      className={`${styles.btn} ${active ? styles.btnActive : ''}`}
      onClick={onClick}
      disabled={disabled}
      title={title}
    >
      Levels
    </button>
  );
}
