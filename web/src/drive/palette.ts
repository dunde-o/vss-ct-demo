export interface Palette {
  ink: string; ink3: string; line: string; fault: string; plot: string; sans: string; mono: string;
}

export const readPalette = (): Palette => {
  const style = getComputedStyle(document.documentElement);
  const get = (name: string) => style.getPropertyValue(name).trim();
  return {
    ink: get('--ink'),
    ink3: get('--ink-3'),
    line: get('--line'),
    fault: get('--fault'),
    plot: get('--plot'),
    sans: get('--sans'),
    mono: get('--mono'),
  };
};
