"""Capture decision inputs from the existing Northwind graph experiments.

Run from the existing research environment with container neo4j-bi active.
No transaction is committed and no historical file is overwritten.
"""
import json
import math
import sqlite3
import subprocess
from pathlib import Path

import pandas as pd
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'results'
OUT = ROOT / 'extensions' / 'results'
DETAIL = OUT / 'northwind_decision_inputs.csv'
VALIDATION = OUT / 'northwind_decision_input_validation.csv'
BUDGETS = (1, 100, 1000)
SYSTEMS = ('A', 'B', 'C')
ABS_TOL = 0.01  # sales units
METRIC_TOL = 1e-5  # percentage points


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


# Same paths and update procedures as original Steps 31 and 34.
QUERIES = {
    'A': '''MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine)
            RETURN o.ShipRegion AS Region,''',
    'B': '''MATCH (t:BMetadataValue {category:'ShipRegion'})
             <-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine)
            RETURN t.value AS Region,''',
    'C': '''MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)
             <-[:IN_COUNTRY]-(:CCity)<-[:SHIPS_TO]-(o:COrder)
             -[:HAS_LINE]->(l:COrderLine)
            RETURN r.name AS Region,''',
}
AGG = '''count(l) AS LineItems,
          sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) AS NetSales'''
RENAME = {
    'A': '''MATCH (o:AOrder {ShipRegion:$old})
            WITH o ORDER BY o.OrderID LIMIT $budget
            SET o.ShipRegion=$new''',
    'B': '''MATCH (t:BMetadataValue {category:'ShipRegion',value:$old})
            WITH t LIMIT $budget SET t.value=$new''',
    'C': '''MATCH (r:CRegion {name:$old})
            WITH r LIMIT $budget SET r.name=$new''',
}
RECLASSIFY = {
    'A': '''MATCH (o:AOrder {ShipCountry:$country})
            WITH o ORDER BY o.OrderID LIMIT $budget
            SET o.ShipRegion=$new''',
    'B': '''MATCH (o:BOrder)-[:HAS_TRAIT]->
                (:BMetadataValue {category:'ShipCountry',value:$country})
            WITH o ORDER BY o.OrderID LIMIT $budget
            MATCH (o)-[r:HAS_TRAIT]->(:BMetadataValue {category:'ShipRegion'})
            MATCH (t:BMetadataValue {category:'ShipRegion',value:$new})
            DELETE r MERGE (o)-[:HAS_TRAIT]->(t)''',
    'C': '''MATCH (c:CCountry {name:$country})-[r:IN_REGION]->(:CRegion)
            WITH c,r LIMIT $budget
            MATCH (t:CRegion {name:$new})
            DELETE r MERGE (c)-[:IN_REGION]->(t)''',
}


def query(tx, system):
    rows = [r.data() for r in tx.run(QUERIES[system] + AGG)]
    frame = pd.DataFrame(rows).set_index('Region')
    require(frame.index.is_unique and not frame.index.hasnans,
            f'{system}: invalid region identifiers')
    require(frame.NetSales.notna().all() and (frame.NetSales >= 0).all(),
            f'{system}: invalid aggregate values')
    return frame


def rankings(series):
    # Same deterministic tie-breaking as the original experiments.
    return series.sort_index().sort_values(ascending=False, kind='stable').index.tolist()


def same_metric(actual, recorded, name):
    require(math.isclose(float(actual), float(recorded), rel_tol=0,
                         abs_tol=METRIC_TOL),
            f'{name}: reproduced {actual}, historical {recorded}')


def main():
    require((ROOT / 'data' / 'northwind.db').is_file(), 'Northwind source missing')
    require(not DETAIL.exists() and not VALIDATION.exists(),
            'Output already exists; preserve it and use a new run directory.')
    OUT.mkdir(parents=True, exist_ok=True)

    # Independent reference from unchanged SQLite, not from either graph.
    uri = (ROOT / 'data' / 'northwind.db').as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as conn:
        source = pd.read_sql_query('''
            SELECT o.ShipCountry AS Country, o.ShipRegion AS Region,
                   COUNT(*) AS LineItems,
                   SUM(d.UnitPrice*d.Quantity*(1.0-d.Discount)) AS NetSales
            FROM Orders o JOIN [Order Details] d ON o.OrderID=d.OrderID
            GROUP BY o.ShipCountry,o.ShipRegion
        ''', conn)
    require(source[['Country', 'Region']].notna().all().all(), 'Missing source geography')
    require(source.groupby('Country').Region.nunique().eq(1).all(),
            'Country-to-region source dependency no longer holds')
    base = source.groupby('Region')[['LineItems', 'NetSales']].sum()
    regions = sorted(base.index)
    countries = sorted(source.Country.unique())
    require(len(regions) == 9 and len(countries) == 21, 'Unexpected geography counts')
    require(int(base.LineItems.sum()) == 609283, 'Unexpected line item count')
    archived = pd.read_csv(RESULTS / 'kpi_reference_regional_sales.csv').set_index('Region')
    require(set(base.index) == set(archived.index), 'Reference region mismatch')
    archived = archived.reindex(base.index)
    require(base.LineItems.eq(archived.LineItems).all(), 'Reference count mismatch')
    require((base.NetSales - archived.NetSales).abs().le(ABS_TOL).all(),
            'Reference sales mismatch')

    rename_hist = pd.read_csv(RESULTS / 'decision_reliability_raw.csv').set_index(
        ['System', 'Region', 'Budget'], verify_integrity=True)
    reclass_hist = pd.read_csv(RESULTS / 'reclassification_generalization_raw.csv').set_index(
        ['System', 'Country', 'Budget'], verify_integrity=True)
    require(len(rename_hist) == 81 and len(reclass_hist) == 189, 'Historical scenario counts differ')

    # Use the existing container configuration without printing or storing a password.
    raw = json.loads(subprocess.check_output(['docker', 'inspect', 'neo4j-bi']))[0]
    require(raw['State']['Running'], 'neo4j-bi is not running')
    auth = next(x.split('=', 1)[1] for x in raw['Config']['Env'] if x.startswith('NEO4J_AUTH='))
    user, password = auth.split('/', 1)
    details, validations = [], []

    def baseline(session, stage):
        for system in SYSTEMS:
            with session.begin_transaction() as tx:
                observed = query(tx, system)
                tx.rollback()
            require(set(observed.index) == set(base.index), f'{stage} {system}: region mismatch')
            observed = observed.reindex(base.index)
            require(observed.LineItems.eq(base.LineItems).all(), f'{stage} {system}: count mismatch')
            require((observed.NetSales-base.NetSales).abs().le(ABS_TOL).all(),
                    f'{stage} {system}: revenue mismatch')
        print(f'{stage} baseline validation: PASSED (A, B, C)', flush=True)

    def scenario(session, operation, label, old, new, expected, official, budget):
        for system in SYSTEMS:
            with session.begin_transaction() as tx:
                cypher = RENAME[system] if operation == 'Rename' else RECLASSIFY[system]
                tx.run(cypher, old=old, new=new, country=label, budget=budget).consume()
                actual = query(tx, system)
                tx.rollback()  # deliberately no committed business update
            require(int(actual.LineItems.sum()) == int(base.LineItems.sum()), 'Sales lines changed')
            require(abs(actual.NetSales.sum()-base.NetSales.sum()) <= ABS_TOL, 'Total revenue changed')
            # Include stale report labels in the capture; mark whether they are valid decision alternatives.
            keys = sorted(set(expected.index) | set(actual.index) | set(official))
            e = expected.NetSales.reindex(keys, fill_value=0.0)
            a = actual.NetSales.reindex(keys, fill_value=0.0)
            wape = 100.0 * (e-a).abs().sum()/e.sum()
            if operation == 'Rename':
                # Official labels are exactly the original report filtering policy.
                old_rank = rankings(expected.NetSales)
                actual_rank = rankings(actual.NetSales.loc[actual.index.isin(official)])
                target_error = 100.0 * abs(e[new]-a[new])/e[new]
                record = rename_hist.loc[(system, label, budget)]
                same_metric(target_error, record.KPIErrorPercent, 'Target KPI error')
                same_metric(int(actual_rank[0] == old_rank[0]), record.Top1Correct, 'Top1')
            else:
                old_rank = rankings(expected.NetSales)
                actual_rank = rankings(actual.NetSales)
                target_error = None
                record = reclass_hist.loc[(system, label, budget)]
                require(record.TargetRegion == new, 'Historical target region differs')
                same_metric(wape, record.WAPE, 'Reclassification WAPE')
            top3 = int(set(old_rank[:3]) == set(actual_rank[:3]))
            same_metric(top3, record.Top3Correct, 'Top3')
            validations.append({'Operation': operation, 'Scenario': label, 'System': system,
                                'Budget': budget, 'WAPE_Percent': wape,
                                'TargetKPIErrorPercent': target_error, 'Top3Correct': top3,
                                'HistoricalMetricsMatched': True, 'TotalsPreserved': True})
            for k in keys:
                details.append({'Dataset': 'Northwind', 'Operation': operation, 'Scenario': label,
                                'OldRegion': old, 'NewRegion': new, 'Budget': budget,
                                'System': system, 'Group': k, 'OfficialGroup': k in official,
                                'ReferenceSales': float(e[k]), 'ActualSales': float(a[k]),
                                'ReferenceLineItems': int(expected.LineItems.get(k, 0)),
                                'ActualLineItems': int(actual.LineItems.get(k, 0))})

    with GraphDatabase.driver('bolt://127.0.0.1:7687', auth=(user, password)) as driver:
        driver.verify_connectivity()
        with driver.session(database='neo4j') as session:
            baseline(session, 'Before')
            for old in regions:
                new = old + ' Updated'
                expected = base.rename(index={old: new})
                for budget in BUDGETS:
                    scenario(session, 'Rename', old, old, new, expected, set(expected.index), budget)
                print(f'Rename completed: {old}', flush=True)
            for country in countries:
                old = source.loc[source.Country == country, 'Region'].iloc[0]
                new = regions[(regions.index(old)+1) % len(regions)]
                updated = source.copy()
                updated.loc[updated.Country == country, 'Region'] = new
                expected = updated.groupby('Region')[['LineItems', 'NetSales']].sum()
                for budget in BUDGETS:
                    # Even a region that has zero demand remains an eligible business region.
                    scenario(session, 'Reclassification', country, old, new, expected, set(regions), budget)
                print(f'Reclassification completed: {country}', flush=True)
            baseline(session, 'After rollback')

    audit = pd.DataFrame(validations)
    require(len(audit) == 270, 'Expected 270 architecture-scenario observations')
    require(not audit.duplicated(['Operation', 'Scenario', 'System', 'Budget']).any(), 'Duplicate scenarios')
    frame = pd.DataFrame(details)
    require(not frame.duplicated(['Operation', 'Scenario', 'System', 'Budget', 'Group']).any(), 'Duplicate KPI groups')
    # Exclusive creation refuses to overwrite an existing output.
    frame.to_csv(DETAIL, index=False, mode='x')
    audit.to_csv(VALIDATION, index=False, mode='x')
    print('\nVALIDATION RESULTS')
    print(audit.groupby(['Operation', 'System']).HistoricalMetricsMatched.agg(['count', 'sum']).to_string())
    print('KPI detail rows:', len(frame))
    print('Historical scenario validation: PASSED (270/270)')
    print('Original graph baseline restored: PASSED')


if __name__ == '__main__':
    main()
