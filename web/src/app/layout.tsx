import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Research Metadata Knowledge Graph",
  description: "Search, explore and curate open research outputs, people, organisations and subjects.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="nav">
          <strong>Research Metadata KG</strong>
          <Link href="/">Search</Link>
          <Link href="/ask">Ask the graph</Link>
          <Link href="/sparql">SPARQL</Link>
          <Link href="/quality">Quality</Link>
          <Link href="/curation">Curation</Link>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
