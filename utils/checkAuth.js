import jwt from 'jsonwebtoken';

export default (req, res, next) => {
    const token = (req.headers.authorization || '').replace(/Bearer\s?/, '');

    if (token) {
        try {
            const decoded = jwt.verify(token, process.env.JWT_SECRET, { algorithms: ['HS256'] });
            req.userId = decoded._id;
            next();
        } catch {
            return res.status(403).json({
                message: 'Acces denied',
            });
        }
    } else {
        return res.status(403).json({
            message: 'Acces denied',
        });
    }
};
