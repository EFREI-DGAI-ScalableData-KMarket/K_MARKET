package com.kmarket.ordersservice.catalog;

import java.util.Collection;
import java.util.Map;

public interface ProductCatalog {
    Map<Integer, CatalogProduct> fetchByIds(Collection<Integer> productIds);
}
