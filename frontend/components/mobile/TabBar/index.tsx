import { Text } from '@/components/primitives';
import { TABS, type MobileRoute } from '@/lib/mobile/router';
import styles from './TabBar.module.css';

export function TabBar({ current }: { current: MobileRoute['screen'] }) {
  return (
    <nav className={styles.bar} aria-label="Sections">
      {TABS.map((tab) => {
        const active = tab.screen === current;
        return (
          <a key={tab.screen} href={tab.hash} className={styles.tab} aria-current={active ? 'page' : undefined}>
            <Text size={12} tone={active ? 'accent' : 'secondary'}>{tab.label}</Text>
          </a>
        );
      })}
    </nav>
  );
}
