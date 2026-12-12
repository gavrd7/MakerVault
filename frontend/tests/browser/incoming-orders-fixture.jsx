import React, {useState} from "react";
import {createRoot} from "react-dom/client";
import {AllCommunityModule, ModuleRegistry} from "ag-grid-community";
import InventoryPage from "../../src/components/InventoryPage.jsx";
import "../../src/styles.css";

ModuleRegistry.registerModules([AllCommunityModule]);
function App() {
  const [inventory, setInventory] = useState([]);
  return <InventoryPage inventory={inventory} setInventory={setInventory} projects={[]} components={[]} boards={[]}
    config={{currency: "GBP", permissions: {add_inventory: true, change_inventory: true, add_file: true, change_project: true}}}
    refreshDashboard={async () => {}}/>;
}
createRoot(document.getElementById("root")).render(<App/>);
