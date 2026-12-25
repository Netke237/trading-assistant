import { fireEvent, render, screen } from '@testing-library/react';
import DrawingToolbar from '.';

const base = {
  active: 'cursor' as const,
  onChange: jest.fn(),
  onClear: jest.fn(),
  color: '#dddddd',
  onColorChange: jest.fn(),
};

describe('DrawingToolbar hide button', () => {
  it('offers to hide while drawings show, and to show while they are hidden', () => {
    const onToggleHidden = jest.fn();
    const { rerender } = render(<DrawingToolbar {...base} drawingsHidden={false} onToggleHidden={onToggleHidden} />);
    const button = screen.getByTitle('Hide drawings');
    expect(button.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(button);
    expect(onToggleHidden).toHaveBeenCalledTimes(1);

    rerender(<DrawingToolbar {...base} drawingsHidden onToggleHidden={onToggleHidden} />);
    expect(screen.getByTitle('Show drawings').getAttribute('aria-pressed')).toBe('true');
    expect(screen.queryByTitle('Hide drawings')).toBeNull();
  });
});

describe('DrawingToolbar Fibonacci button', () => {
  it('picks the fib tool', () => {
    const onChange = jest.fn();
    render(<DrawingToolbar {...base} onChange={onChange} drawingsHidden={false} onToggleHidden={jest.fn()} />);
    fireEvent.click(screen.getByTitle('Fibonacci retracement'));
    expect(onChange).toHaveBeenCalledWith('fib');
  });
});

describe('DrawingToolbar Parallel channel button', () => {
  it('picks the channel tool', () => {
    const onChange = jest.fn();
    render(<DrawingToolbar {...base} onChange={onChange} drawingsHidden={false} onToggleHidden={jest.fn()} />);
    fireEvent.click(screen.getByTitle('Parallel channel'));
    expect(onChange).toHaveBeenCalledWith('channel');
  });
});
