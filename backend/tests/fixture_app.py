"""Tiny Express + React + Mongoose + MySQL fixture app used by parser and API tests."""

import json

FULLSTACK_APP: dict[str, str] = {
    "backend/package.json": json.dumps(
        {
            "name": "fx-backend",
            "main": "server.js",
            "dependencies": {"express": "^4.19.0", "mongoose": "^8.0.0", "mysql2": "^3.0.0"},
        }
    ),
    "backend/server.js": """const express = require('express');
const mongoose = require('mongoose');
const userRoutes = require('./routes/users');
const apiRouter = require('./routes/api');
const app = express();
app.use(express.json());
app.use('/api', apiRouter);
app.get('/health', (req, res) => res.json({ ok: true }));
app.listen(3000);
module.exports = app;
""",
    "backend/db.js": """const mysql = require('mysql2/promise');
module.exports = mysql.createPool({ host: 'localhost' });
""",
    "backend/routes/api.js": """const { Router } = require('express');
const users = require('./users');
const orders = require('./orders');
const router = Router();
router.use('/users', users);
router.use('/orders', orders);
module.exports = router;
""",
    "backend/routes/users.js": """const express = require('express');
const ctrl = require('../controllers/userController');
const { requireAuth } = require('../middleware/auth');
const validate = () => (req, res, next) => next();
const router = express.Router();

router.get('/', ctrl.listUsers);
router.get('/:id', requireAuth, ctrl.getUser);
router.post('/', requireAuth, validate(), ctrl.createUser);
router.route('/:id/orders').get(ctrl.listUserOrders).post(requireAuth, ctrl.createUserOrder);

module.exports = router;
""",
    "backend/routes/orders.js": """import express from 'express';
import { getOrders } from '../services/orderService.js';
const router = express.Router();
router.get('/', async (req, res) => { res.json(await getOrders()); });
router.delete('/:id', (req, res) => res.sendStatus(204));
export default router;
""",
    "backend/middleware/auth.js": """exports.requireAuth = (req, res, next) => next();
""",
    "backend/controllers/userController.js": """const User = require('../models/User');
const { findUsers } = require('../services/userService');
exports.listUsers = async (req, res) => { res.json(await findUsers()); };
exports.getUser = async (req, res) => { res.json(await User.findById(req.params.id)); };
exports.createUser = async (req, res) => { res.status(201).json(await User.create(req.body)); };
exports.listUserOrders = async (req, res) => { res.json([]); };
exports.createUserOrder = async (req, res) => { res.status(201).json({}); };
""",
    "backend/services/userService.js": """const pool = require('../db');
async function findUsers() {
  const [rows] = await pool.query('SELECT id, name FROM users WHERE active = ?', [1]);
  return rows;
}
async function removeUser(id) {
  return pool.execute(`DELETE FROM users WHERE id = ${id}`);
}
module.exports = { findUsers, removeUser };
""",
    "backend/services/orderService.js": """import pool from '../db.js';
export async function getOrders() {
  const [rows] = await pool.query("SELECT o.id FROM orders o JOIN users u ON u.id = o.user_id");
  return rows;
}
""",
    "backend/models/User.js": """const mongoose = require('mongoose');
const { Schema } = mongoose;
const userSchema = new Schema({
  name: { type: String, required: true },
  email: { type: String, required: true, unique: true },
  age: Number,
  tags: [String],
  profile: { bio: String, avatar: String },
  orders: [{ type: Schema.Types.ObjectId, ref: 'Order' }],
  manager: { type: mongoose.Schema.Types.ObjectId, ref: 'User' },
}, { timestamps: true });
module.exports = mongoose.model('User', userSchema);
""",
    "backend/models/Order.ts": """import mongoose, { Schema, Document } from 'mongoose';
export interface IOrder extends Document { total: number }
const OrderSchema = new Schema<IOrder>({
  user: { type: Schema.Types.ObjectId, ref: 'User', required: true },
  total: { type: Number, default: 0 },
});
export default mongoose.model<IOrder>('Order', OrderSchema);
""",
    "frontend/package.json": json.dumps(
        {
            "name": "fx-frontend",
            "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", "axios": "^1.7.0"},
            "devDependencies": {"vite": "^5.4.0"},
        }
    ),
    "frontend/index.html": "<div id='root'></div>",
    "frontend/src/main.jsx": """import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
ReactDOM.createRoot(document.getElementById('root')).render(<App />);
""",
    "frontend/src/App.jsx": """import UserList from './components/UserList';
export default function App() {
  return <UserList title="Users" />;
}
""",
    "frontend/src/components/UserList.jsx": """import React, { useState, useEffect } from 'react';
import axios from 'axios';
import UserCard from './UserCard';
import useUsers from '../hooks/useUsers';

export default function UserList({ title, onSelect }) {
  const [filter, setFilter] = useState('');
  const { users } = useUsers();
  useEffect(() => {
    fetch('/api/orders').then((r) => r.json());
  }, []);
  async function remove(id) {
    await axios.delete(`/api/users/${id}`);
  }
  return (
    <div>
      <h2>{title}</h2>
      {users.map((u) => <UserCard key={u.id} user={u} onSelect={onSelect} />)}
    </div>
  );
}
""",
    "frontend/src/components/UserCard.jsx": """import React, { memo } from 'react';
const UserCard = memo(({ user, onSelect = () => {} }) => (
  <button onClick={() => onSelect(user)}>{user.name}</button>
));
export default UserCard;
""",
    "frontend/src/hooks/useUsers.js": """import { useState, useEffect } from 'react';
import api from '../api/client';
export default function useUsers() {
  const [users, setUsers] = useState([]);
  useEffect(() => { api.get('/api/users').then((res) => setUsers(res.data)); }, []);
  return { users };
}
""",
    "frontend/src/api/client.js": """import axios from 'axios';
export default axios.create({ baseURL: '/' });
""",
}