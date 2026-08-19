import { ReactNode } from 'react';
import { motion } from 'framer-motion';

export function PageShell({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <motion.main
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: 'easeOut' }}
      className="min-h-screen w-full px-6 pb-10 pt-6 xl:px-10"
    >
      <section className="mb-8 flex flex-col gap-3">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">{title}</p>
            <h1 className="mt-1 text-3xl font-semibold text-white sm:text-4xl">{description}</h1>
          </div>
        </div>
      </section>
      {children}
    </motion.main>
  );
}
