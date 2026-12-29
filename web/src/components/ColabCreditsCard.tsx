import { useState } from 'react';
import { Cloud, RefreshCw } from 'lucide-react';
import type { GpuAccount } from './AccountDirectory';
import { Card } from './ui';
import { CuPlanner } from './CuPlanner';
import { isColabAccountQueryable } from '../lib/colab-check';
import { apiMessage, getColabCredits, type ColabCredits } from '../lib/gpu-api';
import { cuNumber, formatDateTime } from '../lib/ui-helpers';
import styles from '../gpu.module.css';

type CreditCheck = {
  accountId: string;
  result?: ColabCredits;
  error?: string;
};

export function ColabCreditsCard({ accounts, offline, unitRate }: {
  accounts: GpuAccount[];
  offline: boolean;
  unitRate?: number | null;
}) {
  const [selectedAccount, setSelectedAccount] = useState('');
  const [pending, setPending] = useState(false);
  const [check, setCheck] = useState<CreditCheck | null>(null);
  const eligibleAccounts = accounts.filter(isColabAccountQueryable);
  const accountId = eligibleAccounts.find((account) => account.account_id === selectedAccount)?.account_id
    ?? (eligibleAccounts.length === 1 ? eligibleAccounts[0].account_id : '');
  const current = check?.accountId === accountId ? check : null;

  async function checkCredits() {
    if (!accountId || pending || offline) return;
    setPending(true);
    setCheck(null);
    try {
      setCheck({ accountId, result: await getColabCredits(accountId) });
    } catch (cause) {
      setCheck({ accountId, error: apiMessage(cause) });
    } finally {
      setPending(false);
    }
  }

  return (
    <Card icon={<Cloud size={17} strokeWidth={1.6} aria-hidden />} title="Colab 账户余额">
      {offline ? (
        <p className="muted small">离线模式下无法查询余额。</p>
      ) : eligibleAccounts.length === 0 ? (
        <p className="muted small">请先在「设置 › Google 账号」连接 Colab。</p>
      ) : (
        <>
          <div className="field">
            <label htmlFor="colab-credit-account">Colab 账号</label>
            <select id="colab-credit-account" value={accountId} disabled={pending} onChange={(event) => {
              setSelectedAccount(event.target.value);
              setCheck(null);
            }}>
              {eligibleAccounts.length > 1 && <option value="">选择账号</option>}
              {eligibleAccounts.map((account) => (
                <option key={account.account_id} value={account.account_id}>{account.alias}</option>
              ))}
            </select>
          </div>
          <button className="button" type="button" disabled={!accountId || pending} onClick={() => void checkCredits()}>
            <RefreshCw size={15} strokeWidth={1.8} aria-hidden />
            {pending ? '查询中…' : '查询余额'}
          </button>
          <p className="muted small">查询不会启动 Colab 运行时或消耗 CU。</p>
          <div role="status">
            {current?.result && (
              <div className={styles.statBox}>
                <small className="muted">Google 返回的余额</small>
                <strong>{current.result.balance == null ? '未提供' : cuNumber(current.result.balance)}
                  {current.result.balance != null && <em> CU</em>}
                </strong>
                {current.result.plan && <small>Colab {current.result.plan}</small>}
                <small className="muted">查询时间 {formatDateTime(current.result.checked_at * 1000)}</small>
              </div>
            )}
          </div>
          {current?.error && <p className="status error" role="alert">{current.error}</p>}
        </>
      )}
      <CuPlanner key={offline ? 'offline' : accountId} balance={offline ? null : current?.result?.balance} unitRate={unitRate} />
      <p className="muted small"><a href="https://colab.research.google.com/" target="_blank" rel="noreferrer">打开 Google Colab</a></p>
    </Card>
  );
}
