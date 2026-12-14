/** Latest-request-only graph loader. A failed impact selection falls back to plain data. */
export class GraphRequests {
  private generation = 0;
  private impact: string | undefined;
  constructor(
    private readonly load: (args: string[]) => Promise<unknown>,
    private readonly publish: (message: { type: 'data'; payload: unknown } | { type: 'stale' }) => void,
    private readonly report: (error: unknown) => void,
  ) {}

  select(id?: string): Promise<void> {
    this.impact = id;
    return this.refresh();
  }

  dispose(): void { this.generation++; }

  async refresh(): Promise<void> {
    const request = ++this.generation;
    const impact = this.impact;
    try {
      const payload = await this.load(['export', 'json', ...(impact ? ['--impact', impact] : [])]);
      if (request === this.generation) this.publish({ type: 'data', payload });
    } catch (error) {
      if (request !== this.generation) return;
      if (impact) {
        this.impact = undefined;
        this.publish({ type: 'stale' });
        await this.refresh();
      } else {
        this.publish({ type: 'stale' });
        this.report(error);
      }
    }
  }
}
