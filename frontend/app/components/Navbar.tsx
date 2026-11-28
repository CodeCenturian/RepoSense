import { ArrowUpRight, Code2, Github } from "lucide-react";

export default function Navbar() {
  return (
    <header className="site-header">
      <div className="header-inner">
        <a className="brand" href="./" aria-label="RepoSense home">
          <span><Code2 size={23} strokeWidth={2.3} /></span>
          RepoSense
        </a>
        <a className="github-link" href="https://github.com/CodeCenturian/RepoSense" target="_blank" rel="noreferrer">
          <Github size={17} /> GitHub <ArrowUpRight size={14} />
        </a>
      </div>
    </header>
  );
}
