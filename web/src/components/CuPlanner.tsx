import { useState } from 'react';
import { Calculator } from 'lucide-react';
import { hourlyRate, planCu } from '../lib/cu-planner';
import { cuNumber } from '../lib/ui-helpers';
import styles from '../gpu.module.css';

function units(value: number) {
  return `${value > 0 && value < 0.01 ? '<0.01' : cuNumber(value)} CU`;
}

function duration(minutes: number) {
  if (minutes < 60) return `${minutes} 分钟`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)} 小时${rest ? ` ${rest} 分钟` : ''}`;
}

export function CuPlanner({ balance, unitRate }: { balance?: number | null; unitRate?: number | null }) {
  const [customRate, setCustomRate] = useState<string | null>(null);
  const [minutes, setMinutes] = useState('60');
  const [manualBalance, setManualBalance] = useState('');
  const rate = customRate ?? hourlyRate(unitRate);
  const available = balance ?? (manualBalance === '' ? null : Number(manualBalance));
  const plan = planCu(Number(rate), Number(minutes), available);

  return (
    <details id="cu-planner" className={`foldable ${styles.planner}`} onToggle={event => {
      if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: 'nearest' });
    }}>
      <summary>
        <span className={styles.advTitle}><Calculator size={16} aria-hidden />CU 用量计算器</span>
      </summary>
      <div className="foldContent">
        <div className={styles.grid2}>
          <div className="field">
            <label htmlFor="cu-plan-rate">费率（CU/小时）</label>
            <input id="cu-plan-rate" type="number" inputMode="decimal" min="0" step="any"
              value={rate} onChange={event => setCustomRate(event.target.value)} placeholder="输入费率" />
          </div>
          <div className="field">
            <label htmlFor="cu-plan-minutes">计划时长（分钟）</label>
            <input id="cu-plan-minutes" type="number" inputMode="numeric" min="1" step="1"
              value={minutes} onChange={event => setMinutes(event.target.value)} />
          </div>
        </div>
        {balance == null ? (
          <div className="field">
            <label htmlFor="cu-plan-balance">手动余额（CU，可选）</label>
            <input id="cu-plan-balance" type="number" inputMode="decimal" min="0" step="any"
              value={manualBalance} onChange={event => setManualBalance(event.target.value)} placeholder="填写后可估算可用时长" />
          </div>
        ) : <p className={styles.hint}>按本次查询的余额 {units(balance)} 估算</p>}
        <div role="status" aria-label="CU 估算结果" aria-atomic="true" className={styles.plannerResults}>
          {!rate ? <p>输入每小时消耗的 CU，查看预计用量。</p> : !plan ? (
            <p className={styles.budgetWarning}>请输入正数费率、正整数分钟数和非负余额。</p>
          ) : (
            <>
              <div><span>预计用量</span><strong>{units(plan.cost)}</strong></div>
              {plan.remaining != null && (
                <div className={plan.remaining < 0 ? styles.budgetWarning : undefined}>
                  <span>{plan.remaining < 0 ? '余额不足，还差' : '预计剩余'}</span>
                  <strong>{units(Math.abs(plan.remaining))}</strong>
                </div>
              )}
              {plan.availableMinutes != null && (
                <div><span>当前余额可用时长</span><strong>
                  {plan.availableMinutes === 0 && available ? '不足 1 分钟' : duration(plan.availableMinutes)}
                </strong></div>
              )}
            </>
          )}
        </div>
        <p className={styles.hint}>
          {customRate == null && rate && '已将 Studio 费率换算为每小时费率。'}
          按固定费率估算，未考虑预算和单次时长限制。不会修改设置或消耗 CU。
        </p>
      </div>
    </details>
  );
}
