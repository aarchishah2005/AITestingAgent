import { Link, Route, Routes } from "react-router-dom";
import FeatureUmlPage from "./pages/FeatureUmlPage";
import StackPage from "./pages/StackPage";
import TestingPage from "./pages/TestingPage";
import UmlPage from "./pages/UmlPage";
import UploadPage from "./pages/UploadPage";

export default function App() {
  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">UML + Testing Platform</Link>
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<UploadPage />} />
          <Route path="/projects/:projectId" element={<StackPage />} />
          <Route path="/projects/:projectId/uml" element={<UmlPage />} />
          <Route path="/projects/:projectId/uml/:featureId" element={<FeatureUmlPage />} />
          <Route path="/projects/:projectId/testing" element={<TestingPage />} />
          <Route path="*" element={<p>Page not found. <Link to="/">Go home</Link></p>} />
        </Routes>
      </main>
    </div>
  );
}