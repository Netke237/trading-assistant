import { Title } from '@/components/primitives';
import styles from './ScreenFrame.module.css';

/** Heading and vertical rhythm shared by the phone screens. */
export function ScreenFrame({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <section className={styles.screen}>
      <Title as="h1" size={20}>{title}</Title>
      {children}
    </section>
  );
}
