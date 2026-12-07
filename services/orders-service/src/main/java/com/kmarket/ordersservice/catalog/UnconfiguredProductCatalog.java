package com.kmarket.ordersservice.catalog;

import com.kmarket.ordersservice.exception.ApiException;

import java.util.Collection;
import java.util.Map;

public class UnconfiguredProductCatalog implements ProductCatalog {
    @Override
    public Map<Integer, CatalogProduct> fetchByIds(Collection<Integer> productIds) {
        throw ApiException.upstream("Catalog service is not configured (set CATALOG_BASE_URL)");
    }
}
