# Candidate adadb36ae927 (IDENT: `useExchangeRateForm`)

- **Sample position:** 10 (PILOT)
- **Repo:** [erfanansari/kharji](https://github.com/erfanansari/kharji), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/erfanansari/kharji/blob/5b75dae2a9bea67899d4637b59b3c2065ec13c56/AGENTS.md#L24
- **Version written:** 2026-04-13, commit [5b75dae2a9](https://github.com/erfanansari/kharji/commit/5b75dae2a9bea67899d4637b59b3c2065ec13c56)
- **Version live until:** commit [07041e036c](https://github.com/erfanansari/kharji/commit/07041e036c887d7793ba0c546e63b28c55ac74b9)

## Stale line (±3 lines)

````text
     21 | ### Domain Rules
     22 | 
     23 | - All monetary values stored in user's base currency; foreign amounts carry `amountUsd`
>>   24 | - Exchange rates can be fetched automatically or overridden via `useExchangeRateForm`
     25 | - Dates displayed in Jalali format using helpers in `src/utils/date/`
     26 | - Every constant has both English `label` and Persian `labelFa` translation
     27 | - All DB queries filter by `user_id` — enforced via `verifyOwnership`
````

## Cause commit

[de99761277](https://github.com/erfanansari/kharji/commit/de9976127770bf9f24ae74f1f214b682f1cba6ce) (2026-06-26): feat: add multi-currency support


````diff
--- a/src/features/assets/components/AssetForm/index.tsx
+++ b/src/features/assets/components/AssetForm/index.tsx
-import { useExchangeRateForm } from '@hooks/use-exchange-rate-form';
-  const { exchangeRate, isFetchingRate, setUserRate, resetUserRate } = useExchangeRateForm({
--- a/src/features/expenses/components/ExpenseForm/index.tsx
+++ b/src/features/expenses/components/ExpenseForm/index.tsx
-import { useExchangeRateForm } from '@hooks/use-exchange-rate-form';
-  const { exchangeRate, isFetchingRate, setUserRate, resetUserRate } = useExchangeRateForm({
--- a/src/features/income/components/IncomeForm/index.tsx
+++ b/src/features/income/components/IncomeForm/index.tsx
-import { useExchangeRateForm } from '@hooks/use-exchange-rate-form';
-  const { exchangeRate, isFetchingRate, setUserRate, resetUserRate } = useExchangeRateForm({
--- a/src/hooks/use-exchange-rate-form.ts
+++ /dev/null
-export function useExchangeRateForm(options: UseExchangeRateFormOptions = {}) {
````

## Fix

none (still stale at HEAD; resolves again at HEAD: False)

- Stale duration: 109.7 days (right-censored)
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'useExchangeRateForm' occurs in non-doc files (e.g. src/features/assets/components/AssetForm/index.tsx, src/features/expenses/components/ExpenseForm/index.tsx, src/features/income/components/IncomeForm/index.tsx)
- **At end of live window (E):** 'useExchangeRateForm' not found in non-doc files
