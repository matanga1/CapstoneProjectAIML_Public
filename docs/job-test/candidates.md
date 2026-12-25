# Candidate cases for the job test

Status as of late December 2026. **None of these is verified.** Every part-to-model claim below comes from retailer pages, which can't serve as ground truth (the plan requires the manufacturer's own parts lookup or service documents). The model numbers are real ones that appear in the sources. Before any row moves into `cases.csv`, a person confirms it with the manufacturer, ideally against an appliance they own.

## What the research found

| Case | Model | Tested part | What the sources say | Why it isn't verified | Use as |
| --- | --- | --- | --- | --- | --- |
| C01 | Whirlpool WDT730PAHZ0 dishwasher | Drain pump | Retailers (Sears Parts Direct, FiltersFast, PartSelect) list **W10876537** and say it replaces **W10724439**. Whirlpool's own repair parts list for this model (document W11173279, Rev. D) shows the older number **W10724439** | The manufacturer document I could see names the *old* number. Whether Whirlpool's current lookup names the new one isn't confirmed | A normal case with a **superseded part number**. Test the current number and record the old one as an alternate |
| C02 | Whirlpool WRF535SWHZ00 refrigerator | Water filter | Parts pages for this model point to the **EveryDrop Filter 4 (EDR4RXD1)**. A Target listing for **EDRARXD1** names this model. The widely sold **Filter 1 (EDR1RXD1)** is listed for other Whirlpool, Maytag and KitchenAid models | The sources conflict (Filter 4 vs. Filter A), and I haven't seen Whirlpool's own lookup for this model | A possible **near-miss**: tested part EDR1RXD1, a very common filter that appears *not* to fit. Only if Whirlpool's lookup confirms the correct filter and that Filter 1 isn't it |
| C03 | Whirlpool WED5000DW1 and WED5000DW2 electric dryers | Thermal fuse **WP3392519** | Sears Parts Direct lists it for both, and notes it supersedes 3392519. A different part, the thermal cut-off kit **279816**, is a separate item for the same "no heat" symptom | Retailer pages only. I found no manufacturer diagram for these exact models. Sears itself warns that small variations between models can change parts | A normal case, and a useful *confusable-part* check: a retailer that offers 279816 for this symptom isn't wrong, it's a different repair |
| C04 | GE JB645 electric range | 6-inch surface element | Several 6-inch GE elements exist (WB30X218, WB30X342, WB30X356, WB30X359). None of the pages I saw listed JB645 in its compatibility data | Nothing connects any element to this model. A guess would be worse than nothing | **Unresolved.** Look up JB645 in GE's own parts lookup, or replace the case |
| C10 | First Alert SA9120BPCN hardwired smoke alarm | Replacement unit | First Alert's own store marks it **discontinued**. The SA9120BCN is a close sibling, but the page I saw doesn't name it as the successor | The official replacement isn't confirmed | Better as a **discontinued-model** case than the "generic" slot: the correct answer is "this exact unit is gone, here is the successor" |

Not researched yet: the washing machine case (C05), the moderate repair (C06), the dishwasher near-miss (C07), the older range (C09).

## What this says about the plan

The research changed the plan in three ways, now written into [the job test](../agentic-job-test.md):

1. **A part number can have more than one right answer in time.** Manufacturers supersede numbers, and a retailer listing the new one is correct even if the manufacturer's older document shows the old one. The cases file now has an `alternate_part_numbers` column, and the plan says to test the current number.
2. **If trusted sources disagree, the case is dropped.** C02 shows how easily a case can look settled while two sources disagree. A case enters the test only when the manufacturer's own lookup settles it.
3. **Retailer pages are never ground truth,** including the ones I leaned on here. That is exactly why every row above is marked unverified.

## The fastest way to real cases

Photograph the model plate on appliances you own, for the categories in the template. I can then research the parts for those exact models, and you confirm each one in the manufacturer's own parts lookup with the serial number, and by checking the part against the real appliance. That gives ground truth that holds up, and it takes minutes per appliance.

## Sources

- [Whirlpool repair parts list W11173279 Rev. D, covering WDT730PAHZ0](https://www.whirlpool.com/content/dam/global/documents/202301/repair-parts-list-w11173279-revd.pdf)
- [PartSelect: W10876537 drain pump](https://www.partselect.com/PS11738151-Whirlpool-W10876537-Dishwasher-Drain-Pump.htm) (retailer)
- [Whirlpool Parts: WRF535SWHZ00 filter parts](https://www.whirlpoolparts.com/Shop-For-Parts/a4b5c43d2150345/Model-WRF535SWHZ00-Whirlpool-Refrigerator-Filter-Parts) (retailer)
- [Target: EveryDrop Filter A (EDRARXD1)](https://www.target.com/p/everydrop-refrigerator-replacement-water-filter-a-edrarxd1/-/A-92411407) (retailer)
- [Sears Parts Direct: WED5000DW2 dryer parts](https://www.searspartsdirect.com/model/2bmr49dsc3-001198/whirlpool-wed5000dw2-dryer-parts) (retailer)
- [PartSelect: GE WB30X218 element](https://www.partselect.com/PS243999-GE-WB30X218-Surface-Element-6-1325W.htm) (retailer)
- [First Alert store: SA9120BPCN](https://www.firstalertstore.com/store/products/hardwired-ionization-smoke-alarm-with-adapter-plugs-sa9120bpcn.htm) (manufacturer's own store)
