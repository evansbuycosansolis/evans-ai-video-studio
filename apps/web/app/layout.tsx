import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "Evans AI Video Studio",
  description:
    "Your local video editing workspace. Describe it. Generate it. Edit it. Export it.",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
