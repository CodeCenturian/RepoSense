import Image from "next/image";
import { ArrowUpRight, Github } from "lucide-react";

export default function Navbar() {
  return (
    <header className="site-header">
      <div className="header-inner">
        <a className="brand" href="./" aria-label="RepoSense home">
          <Image src="/reposense-mark.png" alt="" width={38} height={38} unoptimized />
          RepoSense
        </a>
        <a className="github-link" href="https://github.com/CodeCenturian/RepoSense" target="_blank" rel="noreferrer">
          <Github size={17} /> GitHub <ArrowUpRight size={14} />
        </a>
      </div>
    </header>
  );
}
