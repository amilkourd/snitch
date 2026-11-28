import "./globals.css";

export const metadata = {
  title: "Snitch",
  description: "Local scam-call guard for Oma",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
