// Runtime globals that React Native (Hermes) provides but the RN TypeScript lib doesn't declare.
declare const performance: {now(): number};
declare function atob(data: string): string;
