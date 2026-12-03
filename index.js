import 'dotenv/config';
import cors from 'cors';
import express from 'express';
import rateLimit from 'express-rate-limit';
import { randomUUID } from 'crypto';
import fs from 'fs';
import path from 'path';
import { pool } from './db.js';
import multer from 'multer';

import { CarsController, UserController } from './controllers/index.js';
import { checkAuth, handleValidationErrors } from './utils/index.js';
import { getVersion } from './utils/version.js';
import {
    createCarValidation,
    updateCarValidation,
    loginValidation,
    registerValidation,
} from './validations.js';

const app = express();

const corsOrigins = (process.env.CORS_ORIGINS || '').split(',').map((o) => o.trim()).filter(Boolean);
if (corsOrigins.length) app.use(cors({ origin: corsOrigins }));
app.disable('x-powered-by');
// Set TRUST_PROXY to the number of reverse proxies in front of the API so limits see the real client address.
if (process.env.TRUST_PROXY) app.set('trust proxy', Number(process.env.TRUST_PROXY) || process.env.TRUST_PROXY);
const rateLimitValue = Number(process.env.RATE_LIMIT);
app.use(
    rateLimit({
        windowMs: 15 * 60 * 1000,
        limit: Number.isFinite(rateLimitValue) && rateLimitValue > 0 ? rateLimitValue : 600,
        standardHeaders: 'draft-7',
        legacyHeaders: false,
        message: { message: 'Too many requests. Please wait a few minutes and try again.' },
    })
);
app.use((_, res, next) => {
    res.set({
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'",
        'Cross-Origin-Resource-Policy': 'cross-origin',
    });
    next();
});

app.get('/health', async (_, res) => {
    try {
        await pool.query('SELECT 1');
        res.json({ status: 'ok' });
    } catch {
        res.status(503).json({ status: 'unavailable' });
    }
});

app.get('/version', (_, res) => {
    res.json(getVersion());
});

const storage = multer.diskStorage({
    destination: (_, __, cb) => {
        if (!fs.existsSync('uploads')) {
            fs.mkdirSync('uploads');
        }
        cb(null, 'uploads');
    },
    filename: (_, file, cb) => {
        cb(null, `${randomUUID()}${path.extname(file.originalname).toLowerCase()}`);
    },
});

const imageTypes = new Set(['.jpg', '.jpeg', '.png', '.webp', '.gif']);
const upload = multer({
    storage,
    limits: { fileSize: 5 * 1024 * 1024, files: 1 },
    fileFilter: (_, file, cb) =>
        cb(null, imageTypes.has(path.extname(file.originalname).toLowerCase()) && file.mimetype.startsWith('image/')),
});

app.use(express.json());
// Uploaded names are random UUIDs, so a file's content never changes.
app.use('/uploads', express.static('uploads', { maxAge: '1y', immutable: true }));

app.post(
    '/auth/login',
    loginValidation,
    handleValidationErrors,
    UserController.login
);
app.post(
    '/auth/register',
    registerValidation,
    handleValidationErrors,
    UserController.register
);
app.get('/auth/me', checkAuth, UserController.getUser);

app.post('/upload', checkAuth, upload.single('image'), (req, res) => {
    if (!req.file) return res.status(400).json({ message: 'A valid image up to 5 MB is required' });
    res.json({
        url: `uploads/${req.file.filename}`,
    });
});

app.get('/cars', CarsController.getAll);
app.get('/cars/:id', CarsController.getOne);
app.post(
    '/cars',
    checkAuth,
    createCarValidation,
    updateCarValidation,
    handleValidationErrors,
    CarsController.setCar
);
app.delete('/cars/:id', checkAuth, CarsController.deleteCar);
app.patch(
    '/cars/:id',
    checkAuth,
    updateCarValidation,
    handleValidationErrors,
    CarsController.updateCar
);

const PORT = process.env.PORT || 5000;

if (process.env.NODE_ENV !== 'test') app.listen(PORT, (err) => {
    if (err) {
        return console.log(err);
    }

    console.log(`Server is listening on port ${PORT}`);
});

export default app;
