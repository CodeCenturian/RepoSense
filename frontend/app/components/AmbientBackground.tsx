export default function AmbientBackground() {
  return (
    <div className="fixed inset-0 -z-10 pointer-events-none overflow-hidden bg-[#090B10]">
      {/* Soft JARVIS ambient glow clouds */}
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[650px] h-[450px] bg-indigo-600/10 rounded-full blur-[140px] pointer-events-none animate-pulse" />
      <div className="absolute bottom-1/3 left-1/3 w-[550px] h-[380px] bg-violet-600/10 rounded-full blur-[160px] pointer-events-none" />
      <div className="absolute top-2/3 right-1/4 w-[480px] h-[320px] bg-sky-600/05 rounded-full blur-[130px] pointer-events-none" />

    </div>
  );
}
