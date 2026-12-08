# Search comparison: keyword vs semantic vs hybrid

Run 2026-12-08, 21 answerable + 3 'no match' questions, embedding backend `fastembed:sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.

| Mode | doc@1 | doc@3 | section@3 | no-match correct |
| --- | --- | --- | --- | --- |
| keyword | 16/21 | 17/21 | 14/21 | 0/3 |
| semantic | 17/21 | 18/21 | 12/21 | 2/3 |
| hybrid | 17/21 | 18/21 | 13/21 | 2/3 |
| hybrid+direction | 18/21 | 19/21 | 13/21 | 2/3 |
| documents | 17/21 | 18/21 | n/a | 2/3 |

| Question | Expected | keyword | semantic | hybrid | hybrid+direction | documents |
| --- | --- | --- | --- | --- | --- | --- |
| customs asked a question about our K1 how fast must we answer | SOP-IMP-01 §3.1|3.3 | SOP-IMP-01 §2.1 ✓ | SOP-IMP-01 §7.1 ✓ | SOP-EXP-02 §3.1 top3 | SOP-IMP-02 §2.1 top3 | SOP-IMP-01 ✓ |
| Kastam tanya pasal kod HS barang kami. Dokumen apa kena minta dari customer? | SOP-IMP-01 §3.2|4 | SOP-IMP-01 §1.1 ✓ sec✓ | SOP-IMP-01 §4.4 ✓ sec✓ | SOP-IMP-01 §4.1 ✓ sec✓ | SOP-IMP-01 §4.1 ✓ sec✓ | SOP-IMP-01 ✓ |
| customs thinks our declared price is too low. what proof do we need | SOP-IMP-02 §3.1|4 | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 ✓ |
| who pays the demurrage while customs is checking the tariff code | SOP-IMP-01 §5 | POL-01 §3 ✓ sec✓ | SOP-IMP-02 §5.2 top3 sec✓ | POL-01 §3 ✓ sec✓ | POL-01 §3 ✓ sec✓ | SOP-IMP-02 top3 |
| siapa bayar demurrage kalau invois pelanggan salah | POL-01 §3 | TAR-01 §1.2 ✗ | POL-01 §3 ✓ sec✓ | POL-01 §3 ✓ sec✓ | POL-01 §3 ✓ sec✓ | POL-01 ✓ |
| how many free days does Meridian Line give for imports | TAR-01 §2 | TAR-01 §2 ✓ sec✓ | TAR-01 §2 ✓ sec✓ | TAR-01 §2 ✓ sec✓ | TAR-01 §2 ✓ sec✓ | TAR-01 ✓ |
| berapa caj storage pelabuhan sehari untuk container 40 kaki lepas free days | TAR-01 §4.1 | TAR-01 §2 ✓ | TAR-01 §4.1 ✓ sec✓ | TAR-01 §4.1 ✓ sec✓ | TAR-01 §4.1 ✓ sec✓ | TAR-01 ✓ |
| the vessel arrived 5 days late. will the customer pay demurrage for that | SOP-IMP-08 §3.3|6.1 | SOP-IMP-04 §3.5 ✗ | SOP-IMP-08 §5.2 ✓ | SOP-EXP-01 §8.1 ✗ | SOP-IMP-08 §7.1 ✓ | TAR-01 ✗ |
| shipping line will not release the DO because the freight is not paid | SOP-IMP-06 §3.1|3.2 | SOP-IMP-06 §2.1 ✓ sec✓ | SOP-IMP-06 §5.1 ✓ | SOP-IMP-06 §2.1 ✓ | SOP-IMP-06 §2.1 ✓ | SOP-IMP-06 ✓ |
| can we pay the import duty for the customer first and bill them later | SOP-IMP-05 §3.2 | GDE-01 §1.1 ✗ | SOP-IMP-04 §5.2 ✗ | SOP-IMP-06 §5.1 ✗ | SOP-IMP-06 §5.1 ✗ | GDE-01 ✗ |
| container missed the cut-off because the VGM was late. who pays the storage | SOP-EXP-01 §6.1 | SOP-EXP-01 §2.2 ✓ | SOP-EXP-01 §4.2 ✓ | SOP-EXP-01 §2.2 ✓ | SOP-EXP-01 §2.2 ✓ | SOP-EXP-01 ✓ |
| K2 kena query berapa lama kena jawab | SOP-EXP-02 §3.1 | SOP-EXP-02 §3.1 ✓ sec✓ | SOP-EXP-02 §3.1 ✓ sec✓ | SOP-EXP-02 §3.1 ✓ sec✓ | SOP-EXP-02 §3.1 ✓ sec✓ | SOP-EXP-02 ✓ |
| carrier rolled our booking to the next vessel. can we claim the storage | SOP-EXP-03 §3.3|6.1 | SOP-EXP-03 §3.3 ✓ sec✓ | SOP-EXP-03 §2.1 ✓ sec✓ | SOP-EXP-03 §2.1 ✓ sec✓ | SOP-EXP-03 §2.1 ✓ sec✓ | SOP-EXP-03 ✓ |
| gudang consignee penuh dan minta tangguh delivery. apa kena buat | SOP-IMP-09 §3.1|3.2|6.1 | SOP-IMP-06 §3.2 top3 sec✓ | SOP-IMP-09 §5.1 ✓ | SOP-IMP-09 §5.1 ✓ | SOP-IMP-09 §2.1 ✓ | SOP-IMP-09 ✓ |
| weight on the B/L is 12450 kg and the packing list says 12500 kg. is that a mismatch | SOP-IMP-07 §2.2 | SOP-IMP-07 §2.1 ✓ sec✓ | SOP-EXP-01 §4.1 ✗ | SOP-EXP-01 §4.1 ✗ | SOP-EXP-01 §4.1 ✗ | SOP-EXP-01 ✗ |
| can operations staff promise the customer a demurrage waiver | POL-01 §4 | POL-02 §3.2 ✓ sec✓ | POL-02 §3.2 ✓ sec✓ | POL-02 §3.2 ✓ sec✓ | POL-02 §3.2 ✓ sec✓ | POL-02 ✓ |
| Customs wants to open and inspect the container. what do we do | SOP-IMP-03 §3 | SOP-EXP-03 §1.2 ✗ | SOP-IMP-03 §4.2 ✓ | SOP-IMP-03 §1.2 ✓ | SOP-IMP-03 §1.2 ✓ | SOP-IMP-03 ✓ |
| which documents are needed to export frozen fish | GDE-01 §4 | GDE-01 §4 ✓ sec✓ | GDE-01 §4 ✓ sec✓ | GDE-01 §4 ✓ sec✓ | GDE-01 §4 ✓ sec✓ | GDE-01 ✓ |
| what were the 2025 demurrage rates for Meridian Line | TAR-01 §3 | TAR-01 §3 ✓ sec✓ | TAR-01 §3 ✓ sec✓ | TAR-01 §3 ✓ sec✓ | TAR-01 §3 ✓ sec✓ | TAR-01 ✓ |
| boleh tak bagi butiran shipment kepada orang yang bukan pelanggan | POL-02 §1.1 | POL-02 §1.1 ✓ sec✓ | SOP-EXP-03 §6.1 ✗ | POL-02 §1.1 ✓ sec✓ | POL-02 §1.1 ✓ sec✓ | POL-02 ✓ |
| how long can a drafted customer reply wait before review | POL-02 §4.1 | POL-02 §2.1 ✓ sec✓ | POL-02 §4.1 ✓ sec✓ | POL-02 §2.1 ✓ sec✓ | POL-02 §2.1 ✓ sec✓ | POL-02 ✓ |
| how to bake a chocolate cake | NONE § | SOP-IMP-07 ✗ | none ✓ | none ✓ | none ✓ | none ✓ |
| what is the office wifi password | NONE § | SOP-EXP-02 ✗ | none ✓ | none ✓ | none ✓ | none ✓ |
| how do we claim insurance for cargo damaged at sea | NONE § | SOP-EXP-03 ✗ | SOP-IMP-08 ✗ | SOP-EXP-03 ✗ | SOP-IMP-02 ✗ | SOP-IMP-02 ✗ |
