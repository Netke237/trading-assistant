import { fireEvent, render, screen } from '@testing-library/react';
import DrawingEditBar from '../index';
import type { Drawing } from '@/types/overlays';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';

const baseRect: Drawing = {
  id: 'd1',
  symbol: 'SPY',
  interval: '1D',
  kind: 'rect',
  points: [
    { time: 1000, price: 100 },
    { time: 2000, price: 120 },
  ],
  color: '#3366ff',
  width: 2,
  createdAt: '2026-12-20T00:00:00Z',
};

const baseText: Drawing = {
  id: 't1',
  symbol: 'SPY',
  interval: '1D',
  kind: 'text',
  points: [{ time: 1000, price: 110 }],
  color: '#ffaa00',
  width: 1,
  text: 'Support',
  createdAt: '2026-12-20T00:00:00Z',
};

describe('DrawingEditBar', () => {
  it('renders colour, thickness 1–4, duplicate, and delete, and hides Edit for non-text drawings', () => {
    render(
      <DrawingEditBar
        drawing={baseRect}
        onColorChange={jest.fn()}
        onWidthChange={jest.fn()}
        onEditText={jest.fn()}
        onDuplicate={jest.fn()}
        onDelete={jest.fn()}
        onToggleLock={jest.fn()}
      />,
    );

    expect(screen.getByRole('toolbar', { name: /drawing edit/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/drawing colour/i)).toHaveValue('#3366ff');
    for (const w of [1, 2, 3, 4]) {
      const btn = screen.getByRole('button', { name: new RegExp(`thickness ${w}`, 'i') });
      expect(btn).toHaveAttribute('aria-pressed', String(w === 2));
    }
    expect(screen.queryByRole('button', { name: /^edit$/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /duplicate/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /delete/i })).toBeInTheDocument();
  });

  it('shows Edit button for text drawings and triggers all callbacks with exact values', () => {
    const onColorChange = jest.fn();
    const onWidthChange = jest.fn();
    const onEditText = jest.fn();
    const onDuplicate = jest.fn();
    const onDelete = jest.fn();

    render(
      <DrawingEditBar
        drawing={baseText}
        onColorChange={onColorChange}
        onWidthChange={onWidthChange}
        onEditText={onEditText}
        onDuplicate={onDuplicate}
        onDelete={onDelete}
        onToggleLock={jest.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText(/drawing colour/i), { target: { value: '#00cc88' } });
    expect(onColorChange).toHaveBeenCalledWith('#00cc88');

    fireEvent.click(screen.getByRole('button', { name: /thickness 3/i }));
    expect(onWidthChange).toHaveBeenCalledWith(3);

    fireEvent.click(screen.getByRole('button', { name: /^edit$/i }));
    expect(onEditText).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /duplicate/i }));
    expect(onDuplicate).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /delete/i }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });
});

describe('DrawingEditBar Fibonacci switches', () => {
  const props = {
    onColorChange: jest.fn(), onWidthChange: jest.fn(), onEditText: jest.fn(),
    onDuplicate: jest.fn(), onDelete: jest.fn(), onToggleLock: jest.fn(),
  };

  beforeEach(() => {
    useDrawingPrefsStore.setState({ fibExtraLevels: false, fibZoneHighlight: true });
  });

  it('shows both switches for a fib drawing and writes them to the browser-wide setting', () => {
    render(<DrawingEditBar drawing={{ ...baseRect, kind: 'fib' }} {...props} />);
    const extra = screen.getByRole('checkbox', { name: 'Extra levels (all Fibonacci)' });
    const zone = screen.getByRole('checkbox', { name: '50–61.8% zone (all Fibonacci)' });
    expect(extra).not.toBeChecked();
    expect(zone).toBeChecked();

    fireEvent.click(extra);
    fireEvent.click(zone);
    expect(useDrawingPrefsStore.getState()).toMatchObject({ fibExtraLevels: true, fibZoneHighlight: false });
    expect(extra).toBeChecked();
    expect(zone).not.toBeChecked();
  });

  it('shows no switches for another kind', () => {
    render(<DrawingEditBar drawing={baseRect} {...props} />);
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });
});

describe('DrawingEditBar channel switch', () => {
  const props = {
    onColorChange: jest.fn(), onWidthChange: jest.fn(), onEditText: jest.fn(),
    onDuplicate: jest.fn(), onDelete: jest.fn(), onToggleLock: jest.fn(),
  };

  it('reads and sets extend right for this channel', () => {
    const onExtendRightChange = jest.fn();
    const channel: Drawing = { ...baseRect, kind: 'channel' };
    const { rerender } = render(<DrawingEditBar drawing={channel} {...props} onExtendRightChange={onExtendRightChange} />);
    const box = screen.getByRole('checkbox', { name: 'Extend right' });
    expect(box).not.toBeChecked();
    fireEvent.click(box);
    expect(onExtendRightChange).toHaveBeenCalledWith(true);

    rerender(<DrawingEditBar drawing={{ ...channel, text: '{"extendRight":true}' }} {...props} onExtendRightChange={onExtendRightChange} />);
    expect(screen.getByRole('checkbox', { name: 'Extend right' })).toBeChecked();
  });
});

describe('DrawingEditBar lock (#1035)', () => {
  const renderBar = (drawing: Drawing) => {
    const props = { onDelete: jest.fn(), onToggleLock: jest.fn() };
    render(
      <DrawingEditBar
        drawing={drawing}
        onColorChange={jest.fn()}
        onWidthChange={jest.fn()}
        onEditText={jest.fn()}
        onDuplicate={jest.fn()}
        {...props}
      />,
    );
    return props;
  };

  it('an unlocked drawing can be locked and deleted', () => {
    const { onDelete, onToggleLock } = renderBar(baseRect);
    fireEvent.click(screen.getByRole('button', { name: 'Lock' }));
    expect(onToggleLock).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it('a locked drawing can be unlocked; Delete is disabled and says why', () => {
    const { onDelete, onToggleLock } = renderBar({ ...baseRect, locked: true });
    const del = screen.getByRole('button', { name: 'Delete' });
    expect(del).toBeDisabled();
    expect(del).toHaveAttribute('title', 'Unlock to delete');
    fireEvent.click(del);
    expect(onDelete).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Unlock' }));
    expect(onToggleLock).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText(/drawing colour/i)).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Duplicate' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Thickness 3' })).toBeEnabled();
  });
});
