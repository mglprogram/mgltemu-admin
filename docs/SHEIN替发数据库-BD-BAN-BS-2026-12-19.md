# SHEIN 替发数据库（BD / BAN / BS，2026-12-19 更新：已去掉 102104-5SetC 的替代/替发）

## BD

**双向替代（equivalents）**
- `2038-4SetA` ↔ `2038-4SetB`
- `204207-4SetA` ↔ `204002-4SetA`
- `2032-4SetA` ↔ `2032-4SetB`
- `2032-4SetA` ↔ `2032-4SetC`
- `2032-4SetB` ↔ `2032-4SetC`

**单向替发（borrow）**
- `H103903-2B1.1` ← `H103903-2B`

**禁借组（no_borrow）**
- 组内互不借：`202504-5SetA`、`202504-5SetB`、`202504-5SetE`、`202504-5SetB1.1`

## BAN

**双向替代（equivalents）**
- `203318-2B` ↔ `MATERNITYSETS-2B`
- `203319-2B` ↔ `MATERNITYSETS-3B`
- `2032-4SetA` ↔ `2032-4SetB`
- `2032-4SetA` ↔ `2032-4SetC`
- `2032-4SetB` ↔ `2032-4SetC`

**单向替发（borrow）**：无

## BS

**双向替代（equivalents）**
- `1040-5SetA` ↔ `R1040-5SetA`
- `1040-5SetA` ↔ `N1040-5SetA`
- `2032-4SetA` ↔ `2032-4SetB`
- `2032-4SetA` ↔ `2032-4SetC`
- `2032-4SetB` ↔ `2032-4SetC`

**单向替发（borrow）**
- `102303-6SetA1.1` ← `102303-6SetA`

## COMMON（BD/BAN/BS 三店通用替发组）

- `203804-4SetA` ← `203804-4SetB`、`203804R-4SetA`、`203804R-4SetB`
- `202304-3BHP` ← `202304-3BHW`
- `202504-5SetB` ← `202504-5SetA`、`202504-5SetE`、`202504-5SetB1.1`
- `202201-5SetA` ← `N202201-5SetA`、`N202201-5SetB`、`N202201-5SetD`
- `102105-3SetD` ← `102105-3BHL`

> 口径：equivalents 本码仓内=0 时取对方同码库存（不相加）；borrow 组内取最大份、不相加、可售≤borrow_days(3天)触发；衍生款(数字后缀)只能单向“衍生←母款”。
