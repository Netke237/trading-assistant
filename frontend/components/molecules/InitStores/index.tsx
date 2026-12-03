'use client';

import { useEffect } from 'react';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useWatchlistStore } from '@/lib/watchlistStore';
import { useWatchedContractsStore } from '@/lib/watchedContractsStore';
import { useSearchProfilesStore } from '@/lib/searchProfilesStore';

export function InitStores() {
  const syncPortfolio = usePortfolioStore((s) => s.syncFromBackend);
  const syncWatchlist = useWatchlistStore((s) => s.syncFromBackend);
  const syncContracts = useWatchedContractsStore((s) => s.syncFromBackend);
  const syncProfiles = useSearchProfilesStore((s) => s.syncFromBackend);

  useEffect(() => {
    // Rehydrate the portfolio from localStorage immediately (skipHydration is true).
    usePortfolioStore.persist.rehydrate();
    // Then overlay with fresh backend data.
    syncPortfolio();
    syncWatchlist();
    syncContracts();
    syncProfiles();
  }, [syncPortfolio, syncWatchlist, syncContracts, syncProfiles]);

  return null;
}
