export type Fixture = {
  id: string;
  title: string;
  isScam: boolean;
  seconds: number;
  expected: Array<{text: string; labels: string[]}>; // the script's caller turns, for comparison
  pcmBase64: string; // caller side, 16 kHz 16-bit LE mono
};
