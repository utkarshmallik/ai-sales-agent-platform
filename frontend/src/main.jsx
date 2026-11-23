// Entry point: mount the <App /> component into <div id="root"> from index.html.
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  // StrictMode runs extra checks in development only (e.g. warns about unsafe code).
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
