import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import WeighSpoolModal from "../../src/components/WeighSpoolModal";
import "../../src/styles.css";
import "../../src/appearance.css";

function Fixture() {
  const [open, setOpen] = useState(false);
  const [updated, setUpdated] = useState(0);
  return <><button onClick={() => setOpen(true)}>Weigh spool</button><p>Updates: {updated}</p>
    {open && <WeighSpoolModal spool={{id: "test-spool", spool_id: "MV-101", filament: "Blue PLA", remaining_weight_g: "620.00"}} onClose={() => setOpen(false)} onChanged={() => setUpdated(n => n + 1)} />}</>;
}

createRoot(document.getElementById("root")).render(<Fixture />);
