import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Jira Release Evidence Agent",
  description: "Evidence-backed release-readiness assessment powered by Jira and LangGraph",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
